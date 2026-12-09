"""羁绊：陪伴和互动累积出来的亲近感。只增不减，没有任何衰减。

来自设计理念的那条约束——**用户连续一周不理它，回来时不会有任何负担**。
所以这里没有「掉线下降」，没有「要每天签到」，点数只会往上涨。

六个等级（名字会显示在右键菜单里，它对主人的称呼也跟着变）::

    1 初遇  0            4 亲近  7,500    （约第 25 天）
    2 眼熟  600  （约第 2 天）    5 默契  18,000   （约第 60 天）
    3 熟络  2,100（约第 7 天）    6 家人  30,000   （约第 100 天）

数值按「每天陪着四小时」校准：每 48 秒 1 点，四小时正好 300 点，所以
第 2、7、25、60、100 天刚好踩在各级的门槛上（``scripts/bond_sim.py`` 可以
把这条曲线打出来看）。互动是锦上添花，各有每日上限——升级靠的是陪着，
不是狂点。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional, Tuple

ACCOMPANY_POINT_SEC = 48.0  # 陪着这么久得 1 点（四小时 = 300 点）
FIRST_BONUS = 10  # 每个「第一次」一次性奖励的点数
FIRSTS = ("first_pat", "first_chat", "first_morph", "first_midnight", "first_festival")

# 每一级多了什么，门槛写在这里，别处都来问（文档和小报里的那张表也对得上）：
#   2 眼熟  睡着会做梦；闲逛时说起今天的事（stages 的话风）
#   3 熟络  追蝴蝶的小动作；第一件要等等级的配饰；要等你们熟一点的剧情片段
#   4 亲近  换称呼（见 LEVELS）；AI 更知道你们处到哪了
#   5 默契  话风（它在等你）
#   6 家人  话风；后来的章节
DREAM_MIN_BOND = 2  # 眼熟之后睡着才会做梦
CHASE_MIN_BOND = 3  # 熟络之后发呆时才会追蝴蝶

# 性格结算的节奏：每过一天朝「这一天的样子」靠近几分之一。处得越久，它越站得住——
# 刚来的那两周和以前一样是七天，亲近以后慢慢变快，最快也要五天。一天之内都看不出来。
PACE_DAYS = (7.0, 7.0, 7.0, 6.0, 5.5, 5.0)


@dataclass(frozen=True)
class BondLevel:
    level: int
    name_zh: str
    name_en: str
    threshold: int  # 累计点数达到它就升到这一级
    address_zh: str  # 它对主人的称呼
    address_en: str

    def display_name(self, lang: str = "zh") -> str:
        return self.name_en if _is_en(lang) else self.name_zh

    def address(self, lang: str = "zh") -> str:
        return self.address_en if _is_en(lang) else self.address_zh


LEVELS: Tuple[BondLevel, ...] = (
    BondLevel(1, "初遇", "First Meet", 0, "主人", "my human"),
    BondLevel(2, "眼熟", "Familiar", 600, "主人", "my human"),
    BondLevel(3, "熟络", "Warm", 2100, "主人", "my human"),
    BondLevel(4, "亲近", "Close", 7500, "老搭档", "old pal"),
    BondLevel(5, "默契", "In Sync", 18000, "铁搭档", "partner"),
    BondLevel(6, "家人", "Family", 30000, "家人", "family"),
)

# 各类来源：每次多少点、每天最多多少点（None 表示没有上限）。
# 投喂一次记一点小分（不爱吃的不记）；做完番茄钟的数额先定在这里，但没有接到加分上
# （只记进陪伴统计）：陪伴不是比赛。
SOURCES: Mapping[str, Tuple[int, Optional[int]]] = {
    "accompany": (1, None),
    "pat": (2, 40),
    "chat": (5, 50),
    "feed": (3, 15),
    "pomodoro": (10, 30),
}


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def level_for(points: int) -> BondLevel:
    """累计点数对应的等级。"""
    pts = max(0, int(points))
    current = LEVELS[0]
    for lv in LEVELS:
        if pts >= lv.threshold:
            current = lv
        else:
            break
    return current


def pace_days(points: int) -> float:
    """性格结算的时间常数（天），按现在的等级。"""
    return PACE_DAYS[min(len(PACE_DAYS), max(1, level_for(points).level)) - 1]


def level_numbered(number: int) -> BondLevel:
    """第 ``number`` 级是哪一档。没有这一级（写小了、写大了）就取最挨着的那一头。

    ``level_for`` 是拿点数来问；这个是拿等级号来问（配饰的解锁条件写的是等级号）。
    """
    wanted = int(number or 0)
    for lv in LEVELS:
        if lv.level >= wanted:
            return lv
    return LEVELS[-1]


def _day_str(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


@dataclass
class BondTracker:
    """羁绊点数。``points`` 只增不减；``today`` 记着今天各类互动已经拿了多少。"""

    points: int = 0
    today_date: str = ""
    today_earned: Dict[str, int] = field(default_factory=dict)
    firsts: Tuple[str, ...] = ()
    reached: Dict[int, str] = field(default_factory=dict)  # 每一级是哪天到的（"年-月-日"）
    _seconds: float = 0.0  # 陪伴计时：不足一个点的零头，不存盘

    @property
    def level(self) -> BondLevel:
        return level_for(self.points)

    def _roll_day(self, now: float) -> None:
        day = _day_str(now)
        if day != self.today_date:
            self.today_date = day
            self.today_earned = {}

    def award(self, source: str, now: float, units: int = 1) -> int:
        """记一次互动，返回实际加了多少点（到了每日上限就是 0）。"""
        if source not in SOURCES or units <= 0:
            return 0
        self._roll_day(now)
        per_unit, daily_cap = SOURCES[source]
        want = per_unit * int(units)
        if daily_cap is None:
            gain = want
        else:
            used = int(self.today_earned.get(source, 0))
            gain = min(want, max(0, daily_cap - used))
            if gain > 0:
                self.today_earned[source] = used + gain
        self.points += gain
        return gain

    def note_level(self, level: int, now: float) -> bool:
        """记下到了第几级。一级只记一回：记下了就不改（时钟往回拨也不改）。"""
        level = int(level)
        if level < 1 or level in self.reached:
            return False
        self.reached[level] = _day_str(now)
        return True

    def levels_reached_between(self, start: str, end: str) -> Tuple[int, ...]:
        """``start`` 那天起、``end`` 那天之前（不含）到过的等级。"""
        return tuple(lv for lv, day in sorted(self.reached.items()) if start <= day < end)

    def award_first(self, milestone: str) -> int:
        """「第一次」的一次性奖励。已经领过就是 0。"""
        if not milestone or milestone in self.firsts:
            return 0
        self.firsts = (*self.firsts, milestone)
        self.points += FIRST_BONUS
        return FIRST_BONUS

    def tick_accompany(self, dt: float, now: float, active: bool = True) -> int:
        """主人在的时候累加陪伴时间，每 ``ACCOMPANY_POINT_SEC`` 秒换 1 点。"""
        if not active or dt <= 0:
            return 0
        self._seconds += float(dt)
        units = int(self._seconds // ACCOMPANY_POINT_SEC)
        if units <= 0:
            return 0
        self._seconds -= units * ACCOMPANY_POINT_SEC
        return self.award("accompany", now, units=units)

    def to_dict(self) -> dict:
        today: Dict[str, object] = {"date": self.today_date}
        for key in sorted(self.today_earned):
            today[key] = int(self.today_earned[key])
        out: Dict[str, object] = {
            "points": int(self.points),
            "today": today,
            "firsts": list(self.firsts),
        }
        if self.reached:
            out["reached"] = {str(lv): day for lv, day in sorted(self.reached.items())}
        return out  # type: ignore[return-value]

    @classmethod
    def from_dict(cls, data: Optional[Mapping]) -> BondTracker:
        """从存档读。缺的、坏的都用默认值补——存档里没有 bond 段的老版本直接能读。"""
        if not isinstance(data, Mapping):
            return cls()
        try:
            points = max(0, int(data.get("points", 0) or 0))
        except (TypeError, ValueError):
            points = 0
        today = data.get("today") if isinstance(data.get("today"), Mapping) else {}
        earned: Dict[str, int] = {}
        for key in SOURCES:
            value = today.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                earned[key] = value
        raw_firsts = data.get("firsts")
        firsts = (
            tuple(str(x) for x in raw_firsts if isinstance(x, str))
            if isinstance(raw_firsts, (list, tuple))
            else ()
        )
        raw_reached = data.get("reached")
        reached: Dict[int, str] = {}
        if isinstance(raw_reached, Mapping):
            for key, day in raw_reached.items():
                try:
                    lv = int(key)
                except (TypeError, ValueError):
                    continue
                text = str(day or "")
                if 1 <= lv <= len(LEVELS) and text:
                    reached[lv] = text
        return cls(
            points=points,
            today_date=str(today.get("date") or ""),
            today_earned=earned,
            firsts=firsts,
            reached=reached,
        )


def simulate_days(
    days: int,
    *,
    hours_per_day: float = 4.0,
    pats_per_day: int = 0,
    chats_per_day: int = 0,
) -> Dict[int, Tuple[int, int]]:
    """按固定的日常模拟若干天，返回 {第几天: (累计点数, 等级)}。给校准曲线用。"""
    tracker = BondTracker()
    base = 1796342400.0  # 固定起点（UTC），只用来把时刻分进不同的「天」
    result: Dict[int, Tuple[int, int]] = {}
    for day in range(1, days + 1):
        now = base + day * 86400.0
        tracker.tick_accompany(hours_per_day * 3600.0, now)
        for _ in range(pats_per_day):
            tracker.award("pat", now)
        for _ in range(chats_per_day):
            tracker.award("chat", now)
        result[day] = (tracker.points, tracker.level.level)
    return result

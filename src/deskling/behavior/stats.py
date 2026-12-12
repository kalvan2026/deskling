"""陪伴统计：按天记下陪着的时间和互动的次数，全在本地。

只用得上两样早就有的信息——空闲检测给出的秒数，和它自己收到的点击、对话。
不采集任何新的信号，不联网，不做排名和比较（陪伴不是比赛）。

存档里是 ``stats`` 一段::

    {"days": {"2000-01-01": {"seconds": 3600.0, "pats": 3, "chats": 1, "pomodoros": 2,
                             "night": 1800.0, "feeds": 4}},
     "shown_new_year": ["2000"], "shown_weeks": ["2000-01-03"]}

``pomodoros`` 是那天陪你一起专注完成的番茄钟个数，``night`` 是其中深夜（22 点到次日 5 点）
陪伴的秒数，``feeds`` 是那天喂了它几口。

``shown_new_year`` 记着哪几年的陪伴卡已经弹过，所以跨年那张卡一年只会出现一次。
``shown_weeks`` 记着哪几周的小报（``behavior/report.py``）已经出过，记的是那一周周一的日期，
只留最近几周。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, Mapping, Tuple

MAX_DAYS_KEPT = 400  # 只留最近这么多天；再多也没人回头看，存档不该无限长大


def day_key(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


def year_of(now: float) -> str:
    return time.strftime("%Y", time.localtime(now))


@dataclass
class DayStat:
    seconds: float = 0.0
    pats: int = 0
    chats: int = 0
    pomodoros: int = 0
    night: float = 0.0  # 其中夜里（22 点到次日 5 点）陪伴的秒数
    feeds: int = 0  # 那天喂了它几口

    def to_dict(self) -> dict:
        out = {
            "seconds": round(float(self.seconds), 1),
            "pats": int(self.pats),
            "chats": int(self.chats),
        }
        if self.pomodoros:
            out["pomodoros"] = int(self.pomodoros)
        if self.night:
            out["night"] = round(float(self.night), 1)
        if self.feeds:
            out["feeds"] = int(self.feeds)
        return out

    @classmethod
    def from_dict(cls, data: object) -> DayStat:
        def number(value, default):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return default
            return max(0, value)

        if not isinstance(data, Mapping):
            return cls()
        return cls(
            seconds=float(number(data.get("seconds"), 0.0)),
            pats=int(number(data.get("pats"), 0)),
            chats=int(number(data.get("chats"), 0)),
            pomodoros=int(number(data.get("pomodoros"), 0)),
            night=float(number(data.get("night"), 0.0)),
            feeds=int(number(data.get("feeds"), 0)),
        )


@dataclass
class CompanionStats:
    days: Dict[str, DayStat] = field(default_factory=dict)
    shown_new_year: Tuple[str, ...] = ()
    shown_weeks: Tuple[str, ...] = ()  # 出过小报的那几周（周一的日期），旧的先丢
    celebrated_months: int = 0  # 月纪念日办到第几个月（领养日起数，只增不减）

    def _today(self, now: float) -> DayStat:
        key = day_key(now)
        stat = self.days.get(key)
        if stat is None:
            stat = DayStat()
            self.days[key] = stat
            self._trim()
        return stat

    def _trim(self) -> None:
        if len(self.days) > MAX_DAYS_KEPT:
            for key in sorted(self.days)[: len(self.days) - MAX_DAYS_KEPT]:
                del self.days[key]

    # ------------------------------------------------------------ 记一笔
    def record_accompany(
        self, dt: float, now: float, active: bool = True, night: bool = False
    ) -> bool:
        """主人在电脑前的时候累加陪伴时间（night 是深夜的那一段）。返回有没有变。"""
        if not active or dt <= 0:
            return False
        today = self._today(now)
        today.seconds += float(dt)
        if night:
            today.night += float(dt)
        return True

    def record_pat(self, now: float) -> None:
        self._today(now).pats += 1

    def record_chat(self, now: float) -> None:
        self._today(now).chats += 1

    def record_feed(self, now: float) -> None:
        """喂了它一口。只是记个数：不拿它算羁绊以外的任何东西。"""
        self._today(now).feeds += 1

    def record_pomodoro(self, now: float) -> None:
        self._today(now).pomodoros += 1

    # ------------------------------------------------------------ 汇总
    def _days(self, year: str = "") -> Dict[str, DayStat]:
        if not year:
            return self.days
        return {k: v for k, v in self.days.items() if k.startswith(year + "-")}

    def seconds(self, year: str = "") -> float:
        return sum(d.seconds for d in self._days(year).values())

    def hours(self, year: str = "") -> float:
        return round(self.seconds(year) / 3600.0, 1)

    def days_together(self, year: str = "") -> int:
        """在一起待过的天数：那天有过陪伴、摸过、聊过、喂过，或者一起专注过。"""
        return sum(
            1
            for d in self._days(year).values()
            if d.seconds > 0 or d.pats or d.chats or d.pomodoros or d.feeds
        )

    def interactions(self, year: str = "") -> int:
        return sum(d.pats + d.chats for d in self._days(year).values())

    def pomodoros(self, year: str = "") -> int:
        return sum(d.pomodoros for d in self._days(year).values())

    def night_seconds(self, year: str = "") -> float:
        """深夜里陪着的小时数（取整）。"""
        return round(sum(d.night for d in self._days(year).values()) / 3600.0)

    def should_show_new_year_card(self, now: float) -> bool:
        """元旦那天要不要弹陪伴卡：一年只弹一次，弹出前先把账记上。"""
        lt = time.localtime(now)
        if lt.tm_mon != 1 or lt.tm_mday != 1:
            return False
        year = str(lt.tm_year)
        if year in self.shown_new_year:
            return False
        self.shown_new_year = (*self.shown_new_year, year)
        return True

    # ------------------------------------------------------------ 存档
    def to_dict(self) -> dict:
        return {
            "days": {k: v.to_dict() for k, v in sorted(self.days.items())},
            "shown_new_year": list(self.shown_new_year),
            "shown_weeks": list(self.shown_weeks),
            "celebrated_months": int(self.celebrated_months),
        }

    @classmethod
    def from_dict(cls, data: object) -> CompanionStats:
        if not isinstance(data, Mapping):
            return cls()
        raw_days = data.get("days")
        days: Dict[str, DayStat] = {}
        if isinstance(raw_days, Mapping):
            for k, v in raw_days.items():
                stat = DayStat.from_dict(v)
                if stat.seconds or stat.pats or stat.chats or stat.pomodoros or stat.feeds:
                    days[str(k)] = stat
        raw_shown = data.get("shown_new_year")
        shown = (
            tuple(str(x) for x in raw_shown if isinstance(x, str))
            if isinstance(raw_shown, (list, tuple))
            else ()
        )
        raw_weeks = data.get("shown_weeks")
        weeks = (
            tuple(str(x) for x in raw_weeks if isinstance(x, str))
            if isinstance(raw_weeks, (list, tuple))
            else ()
        )
        months = data.get("celebrated_months")
        if not isinstance(months, int) or isinstance(months, bool) or months < 0:
            months = 0
        return cls(days=days, shown_new_year=shown, shown_weeks=weeks, celebrated_months=months)


def is_night_time(now: float) -> bool:
    """夜里：22 点到次日 5 点。"""
    hour = time.localtime(now).tm_hour
    return hour >= 22 or hour < 5

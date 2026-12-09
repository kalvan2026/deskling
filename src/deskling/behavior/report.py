"""每周一张的小报：上一周你们处得怎么样。

只用陪伴统计、羁绊和性格里早就有的数，全在本地，不采集任何新东西。一周最多出一张，
出了就记在陪伴统计的 ``shown_weeks`` 里（存档 ``stats`` 段）。出的条件是上一周真的
在一起待过几天——没怎么见面的一周不出，也不提：没有负担，不比较，不催。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional, Tuple

if TYPE_CHECKING:  # 只是给类型标注用，运行时不导入，免得几块行为代码互相牵着
    from deskling.behavior.bond import BondTracker
    from deskling.behavior.personality import Personality
    from deskling.behavior.stats import CompanionStats, DayStat

MIN_DAYS = 2  # 上一周至少这么多天在一起，才值得出一张
KEPT_WEEKS = 8  # 只记着最近这么多张出过了：够认「这周出没出」，存档也不长大


@dataclass(frozen=True)
class WeeklyReport:
    """一张小报上要写的数。``week`` 是那一周周一的日期（``年-月-日``），只用来认是哪一周。"""

    week: str
    days: int  # 在一起的天数
    hours: float  # 陪了多少小时（一位小数）
    pats: int
    chats: int
    pomodoros: int  # 一起专注完成的番茄钟
    feeds: int
    level: int  # 现在到第几级了
    rose: Tuple[int, ...]  # 那一周新到的等级
    traits: Tuple[str, ...]  # 它最近显出来的脾气（behavior/personality.py 的 TRAITS）


def _day(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


def last_week(now: float) -> Tuple[str, str]:
    """上一周（周一到周日）：(周一那天, 下周一那天)。结束的那天不算在内。

    日期都从中午十二点往回数、往前数：避开午夜和夏令时切换的那一小时。
    """
    lt = time.localtime(now)
    noon = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 12, 0, 0, 0, 0, -1))
    back = (lt.tm_wday + 7) * 86400  # tm_wday：周一 是 0
    return _day(noon - back), _day(noon - back + 7 * 86400)


def _together(stat: DayStat) -> bool:
    return bool(stat.seconds > 0 or stat.pats or stat.chats or stat.pomodoros or stat.feeds)


def summarize(stats: CompanionStats, bond: BondTracker, personality: Personality, now: float):
    """把上一周拢一拢。不够格（没怎么见面）就是 None；只算数，不记账。"""
    start, end = last_week(now)
    days = [d for key, d in sorted(stats.days.items()) if start <= key < end]
    days = [d for d in days if _together(d)]
    if len(days) < MIN_DAYS:
        return None
    return WeeklyReport(
        week=start,
        days=len(days),
        hours=round(sum(d.seconds for d in days) / 3600.0, 1),
        pats=sum(d.pats for d in days),
        chats=sum(d.chats for d in days),
        pomodoros=sum(d.pomodoros for d in days),
        feeds=sum(d.feeds for d in days),
        level=bond.level.level,
        rose=bond.levels_reached_between(start, end),
        traits=personality.traits(),
    )


def take_weekly(
    stats: CompanionStats, bond: BondTracker, personality: Personality, now: float
) -> Optional[WeeklyReport]:
    """这一周的小报还没出过、上一周又值得说一说：出一张，记上。别的时候都是 None。"""
    start, _ = last_week(now)
    if start in stats.shown_weeks:
        return None
    report = summarize(stats, bond, personality, now)
    if report is None:
        return None
    stats.shown_weeks = (*stats.shown_weeks, start)[-KEPT_WEEKS:]
    return report

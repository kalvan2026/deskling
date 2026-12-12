"""「它眼里的你」：把已经记下的相处数据拢成一张温柔的画像。

只从陪伴统计（behavior/stats.py 的 days）和羁绊的升级日子（behavior/bond.py 的
reached）里现算，不新采集任何东西，也不另记一套。数字只用来描述，不用来评价：
画像文字里没有「比谁多」「真厉害」，只有「你们」。

心情没有历史可画（只有此刻的值），所以曲线画的是陪伴时长和你动手的次数；
卡上原本写的「心情曲线」在这里换掉了。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import List, Mapping, Optional, Tuple

HALF_YEAR_DAYS = 182  # 热力图的窗口：二十六个星期


def _today(now: float) -> date:
    return date.fromisoformat(time.strftime("%Y-%m-%d", time.localtime(now)))


def _hours(seconds: float) -> float:
    return round(max(0.0, float(seconds)) / 3600.0, 1)


def _stat_number(stat: object, attr: str) -> float:
    """统计里那一天的某个数：对象属性和字典两种样子都认（存盘读回来是字典）。"""
    if isinstance(stat, Mapping):
        return stat.get(attr, 0) or 0
    return getattr(stat, attr, 0) or 0


@dataclass(frozen=True)
class Portrait:
    """一张画像的全部原料。``hour_series`` 和 ``touch_series`` 都是按天升序、
    缺的日子补了零的（画图不用再对日历）。"""

    hour_series: Tuple[Tuple[str, float], ...]  # (日子, 那天陪着的小时)
    touch_series: Tuple[Tuple[str, int], ...]  # (日子, 那天你动手的次数：摸+聊+喂)
    level_marks: Tuple[Tuple[int, str], ...]  # (第几级, 哪天到的手) 窗口内的
    together_days: int  # 窗口里见过面的天数
    total_hours: float  # 窗口里陪着的小时
    best_day: str  # 陪得最久的一天
    best_hours: float  # 那天陪着的小时
    pats: int
    chats: int
    feeds: int
    pomodoros: int
    night_hours: float
    days_total: int  # 窗口一共多少天

    def heat_level(self, day: str) -> int:
        """那一天在热力图上是第几档：0 没见着、1 一会儿、2 半天、3 一整天。"""
        hours = dict(self.hour_series).get(day, 0.0)
        if hours <= 0.0:
            return 0
        if hours < 1.0:
            return 1
        if hours < 4.0:
            return 2
        return 3


def build(
    stats,
    *,
    now: float,
    bond_reached: Optional[Mapping[int, str]] = None,
    days: int = HALF_YEAR_DAYS,
) -> Portrait:
    """把陪伴统计和羁绊升级拢成一张画像。``stats.days`` 的键是 ``年-月-日``。"""
    today = _today(now)
    first = today - timedelta(days=days - 1)
    reached = {int(k): str(v) for k, v in (bond_reached or {}).items()}

    hour_series: List[Tuple[str, float]] = []
    touch_series: List[Tuple[str, int]] = []
    total = 0.0
    together = 0
    pats = chats = feeds = pomodoros = 0
    night = 0.0
    best_day, best_hours = "", 0.0
    for offset in range(days):
        day = (first + timedelta(days=offset)).isoformat()
        stat = stats.days.get(day)
        hours = _hours(_stat_number(stat, "seconds")) if stat is not None else 0.0
        touches = 0
        if stat is not None:
            touches = int(_stat_number(stat, "pats")) + int(_stat_number(stat, "chats"))
            feeds_n = int(_stat_number(stat, "feeds"))
            touches += feeds_n
            feeds += feeds_n
            pats += int(_stat_number(stat, "pats"))
            chats += int(_stat_number(stat, "chats"))
            pomodoros += int(_stat_number(stat, "pomodoros"))
            night += float(_stat_number(stat, "night"))
            total += hours
            if hours > 0.0:
                together += 1
            if hours > best_hours:
                best_day, best_hours = day, hours
        hour_series.append((day, hours))
        touch_series.append((day, touches))

    marks = tuple(
        (level, day)
        for level, day in sorted(reached.items())
        if first.isoformat() <= day <= today.isoformat()
    )
    return Portrait(
        hour_series=tuple(hour_series),
        touch_series=tuple(touch_series),
        level_marks=marks,
        together_days=together,
        total_hours=round(total, 1),
        best_day=best_day,
        best_hours=best_hours,
        pats=pats,
        chats=chats,
        feeds=feeds,
        pomodoros=pomodoros,
        night_hours=round(night / 3600.0, 1),
        days_total=days,
    )


def portrait_lines(p: Portrait, *, pet_name: str = "", lang: str = "zh") -> List[str]:
    """画像的文字：几句描述，不评价、不攀比。词条在 i18n 里（portrait_line_*）。
    窗口里一天都没见过面，就只平静地说一句。"""
    from deskling.core import i18n

    if not any(hours > 0.0 for _, hours in p.hour_series):
        return [i18n.tr("portrait_empty")]
    lines = [i18n.tr("portrait_line_head", name=pet_name or i18n.tr("portrait_default_name"))]
    lines.append(i18n.tr("portrait_line_together", days=p.together_days, total=p.days_total))
    if p.total_hours > 0.0:
        lines.append(i18n.tr("portrait_line_hours", hours=p.total_hours))
    if p.best_day and p.best_hours >= 1.0:
        lines.append(i18n.tr("portrait_line_best", day=_pretty_day(p.best_day), hours=p.best_hours))
    hands = p.pats + p.chats + p.feeds
    if hands > 0:
        lines.append(i18n.tr("portrait_line_hands", pats=p.pats, chats=p.chats, feeds=p.feeds))
    if p.pomodoros > 0:
        lines.append(i18n.tr("portrait_line_focus", count=p.pomodoros))
    if p.night_hours >= 1.0:
        lines.append(i18n.tr("portrait_line_night", hours=p.night_hours))
    if p.level_marks:
        levels = "、".join(
            f"第 {lv} 级" if lang == "zh" else f"level {lv}" for lv, _ in p.level_marks
        )
        lines.append(i18n.tr("portrait_line_levels", levels=levels))
    return lines


def _pretty_day(day: str) -> str:
    """日子写成人话：今年的不带年份，往年的带上（和相册、徽章同一套）。"""
    from deskling.behavior.album import format_day

    return format_day(day)


__all__ = ["Portrait", "HALF_YEAR_DAYS", "build", "portrait_lines"]

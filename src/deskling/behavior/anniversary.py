"""月纪念日：领养日起每个月的同一天。

领养那天是第 0 个月的开始；往后每满一个月的当天是它的月纪念日。当月没有那一天
（1 月 31 日领养，2 月没有 31 日）就落在当月最后一天。错过了不补：那天没开机，
这个月就没有仪式，下个月照常——它记得的是日子，不是打卡。

仪式很小：见面话换成那句「今天满几个月了」，再冒几颗爱心。当天只办一次，
办过没办过记在陪伴统计里（``CompanionStats.celebrated_months``），只增不减。
"""

from __future__ import annotations

import calendar
import time


def _parse(iso: str) -> time.struct_time:
    """存档里的领养时间（``"%Y-%m-%dT%H:%M:%S"`` 前一段）→ 时间元组。"""
    return time.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S")


def _anchor_day(adopted_day: int, year: int, month: int) -> int:
    """这个月的纪念日落在几号：和领养日同一个日子，当月没有就当月最后一天。"""
    return min(int(adopted_day), calendar.monthrange(year, month)[1])


def months_elapsed(iso: str, now: float) -> int:
    """从存档里的领养时间到今天满了几个月。领养当天是第 0 个月；
    读不出来就当不知道领养日，返回 0。"""
    try:
        adopted = _parse(iso)
        today = time.localtime(now)
    except (ValueError, OverflowError, TypeError):
        return 0
    months = (today.tm_year - adopted.tm_year) * 12 + (today.tm_mon - adopted.tm_mon)
    if today.tm_mday < _anchor_day(adopted.tm_mday, today.tm_year, today.tm_mon):
        months -= 1
    return max(0, months)


def due(iso: str, now: float, celebrated: int) -> int:
    """今天该不该办月纪念日：该办返回今天满的月数（比记过的那个大），
    不是纪念日、不知道领养日、或者这个月已经办过了，都返回 0。"""
    months = months_elapsed(iso, now)
    if months < 1 or months <= int(celebrated):
        return 0
    try:
        adopted = _parse(iso)
        today = time.localtime(now)
    except (ValueError, OverflowError, TypeError):
        return 0
    if today.tm_mday != _anchor_day(adopted.tm_mday, today.tm_year, today.tm_mon):
        return 0  # 满月数涨上去之后才来的：昨天的纪念日过了，不补
    return months


def greeting(months: int, lang: str = "zh") -> str:
    """纪念日那句见面话：今天满几个月。就这一句，不轮换，一年十二句各不相同。"""
    if str(lang).startswith("en"):
        return f"Month {months} of us today"
    return f"今天满 {months} 个月了"

"""情人节的心意卡：卡上每一行都从本地记录里来，没有的不编。"""

from __future__ import annotations

import time

from deskling.behavior.cards import MEMORY_MAX_EN, MEMORY_MAX_ZH, NIGHT_MIN_SEC, valentine_card
from deskling.behavior.memory import MemoryItem
from deskling.behavior.stats import CompanionStats, DayStat


def _at(year, month, day, hour=15):
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


VALENTINE = _at(2027, 2, 14)


def _mem(kind, content):
    return MemoryItem("m1", kind, content)


def _stats(**days):
    stats = CompanionStats()
    stats.days.update(days)
    return stats


def _lines(card):
    return list(card.lines)


def test_every_line_comes_from_the_records():
    stats = _stats(
        **{
            "2026-12-28": DayStat(seconds=99, night=NIGHT_MIN_SEC),
            "2027-01-06": DayStat(seconds=99, night=7200.0),
            "2027-01-20": DayStat(seconds=99, night=NIGHT_MIN_SEC - 1),  # 深夜没陪够半小时：不算
        }
    )
    card = valentine_card(
        VALENTINE,
        pet_name="猫猫",
        owner_name="小陈",
        adopted_at="2026-12-24T09:10:00",
        stats=stats,
        memories=[_mem("name", "小陈"), _mem("preference", "喜欢喝拿铁")],
    )
    assert card.title == "二月十四，写给你" and card.to == "小陈" and card.sign == "猫猫"
    assert _lines(card) == [
        "我们是 2026年12月24日 见的第一面",
        "一起熬过 2 个夜",
        "我还记得：喜欢喝拿铁",
    ]
    assert card.closing, "落款前有一句收尾"
    assert "爱" not in "".join(card.lines) + card.closing, "是心意，不是情话"


def test_what_is_not_on_record_is_not_made_up():
    card = valentine_card(VALENTINE, adopted_at=None)
    assert card.to == "" and card.sign == ""
    assert _lines(card) == [
        "哪天见的第一面，我忘了记账",
        "你基本不熬夜，这点很好",
        "先记一笔：你收到了这张卡",
    ]
    # 日期在将来（系统时间被往回调过）：也说忘了，不说胡话
    odd = valentine_card(VALENTINE, adopted_at="2028-05-01T08:00:00")
    assert odd.lines[0] == "哪天见的第一面，我忘了记账"
    for bad in ("not a date", "tomorrow", 1e30, ""):
        assert valentine_card(VALENTINE, adopted_at=bad).lines[0] == "哪天见的第一面，我忘了记账", (
            bad
        )


def test_a_date_that_is_only_a_day_or_a_timestamp_also_counts():
    assert (
        valentine_card(VALENTINE, adopted_at="2026-12-24").lines[0]
        == "我们是 2026年12月24日 见的第一面"
    )
    stamp = str(_at(2026, 12, 24, 9))
    assert (
        valentine_card(VALENTINE, adopted_at=stamp).lines[0] == "我们是 2026年12月24日 见的第一面"
    )


def test_a_number_is_never_read_as_a_compact_date():
    """Python 3.11 起 ``date.fromisoformat("1798102800")`` 能读出 1798 年 10 月 28 日。
    纯数字只能按时间戳读。"""
    line = valentine_card(VALENTINE, adopted_at="1798102800.0").lines[0]
    assert "1798" not in line
    assert "见的第一面" in line, "认出来了，没有当成记不清"


def test_meeting_today_or_yesterday_is_said_differently():
    today = valentine_card(VALENTINE, adopted_at="2027-02-14T00:30:00")
    assert today.lines[0] == "今天算我们认识的第一天"
    yesterday = valentine_card(VALENTINE, adopted_at="2027-02-13T23:50:00")
    assert yesterday.lines[0] == "我们是昨天见的面，像认识了很久"
    this_year = valentine_card(VALENTINE, adopted_at="2027-01-09T08:00:00")
    assert this_year.lines[0] == "我们是 1月9日 见的第一面", "同一年不写年份"


def test_the_small_thing_falls_back_through_the_records():
    stats = _stats(**{"2027-02-12": DayStat(seconds=600, pats=4, pomodoros=0)})
    stats_one = _stats(**{"2027-02-12": DayStat(seconds=600, pats=4, pomodoros=1)})
    assert valentine_card(VALENTINE, stats=stats).lines[2] == "被你摸了 4 下，都没白摸"
    assert valentine_card(VALENTINE, stats=stats_one).lines[2] == "陪你专注了 1 个番茄钟"
    todo = valentine_card(
        VALENTINE, memories=[_mem("fact", "养了只猫"), _mem("todo", "周五交周报")]
    )
    assert todo.lines[2] == "我还记得：周五交周报", "要办的事排在别的前面"
    fact = valentine_card(VALENTINE, memories=[_mem("fact", "养了只猫")])
    assert fact.lines[2] == "我还记得：养了只猫"
    many = _stats(**{f"2027-01-{d:02d}": DayStat(seconds=60) for d in range(1, 21)})
    assert valentine_card(VALENTINE, stats=many).lines[2] == "到今天，在一起 20 天了"
    # 只有名字没有别的：名字写在「写给谁」，不算「记得的一件小事」
    only_name = valentine_card(VALENTINE, owner_name="阿康", memories=[_mem("name", "阿康")])
    assert only_name.to == "阿康" and only_name.lines[2] == "先记一笔：你收到了这张卡"


def test_a_long_memory_is_clipped_and_bad_records_are_ignored():
    long = "我特别喜欢在下雨天喝一杯热热的拿铁然后看窗外发呆"
    limit = MEMORY_MAX_ZH
    card = valentine_card(VALENTINE, memories=[_mem("preference", long)])
    assert card.lines[2] == "我还记得：" + long[: limit - 1] + "…"
    assert len(card.lines[2]) <= 5 + limit
    english = valentine_card(VALENTINE, "en", memories=[_mem("fact", "x" * 90)])
    assert english.lines[2] == "I still remember: " + "x" * (MEMORY_MAX_EN - 1) + "…"
    blank = valentine_card(VALENTINE, memories=[_mem("preference", "  "), None, object()])
    assert blank.lines[2] == "先记一笔：你收到了这张卡"
    assert (
        valentine_card(VALENTINE, stats=object(), memories=object()).lines[1]
        == "你基本不熬夜，这点很好"
    )


def test_in_english():
    stats = _stats(**{"2027-02-13": DayStat(seconds=99, night=3600.0, pats=2)})
    card = valentine_card(
        VALENTINE,
        "en",
        pet_name="Kitty",
        owner_name="Chen",
        adopted_at="2026-12-24T09:10:00",
        stats=stats,
        memories=[_mem("todo", "send the weekly report")],
    )
    assert card.title == "Feb 14, written to you"
    assert _lines(card) == [
        "We first met on Dec 24, 2026",
        "1 late night together",
        "I still remember: send the weekly report",
    ]
    two = valentine_card(
        VALENTINE, "en", stats=_stats(**{"2027-02-13": DayStat(night=3600.0, pomodoros=3)})
    )
    assert (
        two.lines[1] == "1 late night together" and two.lines[2] == "We focused through 3 pomodoros"
    )
    fresh = valentine_card(VALENTINE, "en", adopted_at="2027-02-14T01:00:00")
    assert fresh.lines == (
        "Today counts as day one",
        "You hardly stay up late. Good",
        "First note: you got this card",
    )

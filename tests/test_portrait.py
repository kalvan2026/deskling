"""「它眼里的你」：画像全部从已经记下的数据现算（陪伴统计 + 羁绊升级日子），
不新采集、不另记账。热力图补零对日历；曲线是陪伴时长和你动手的次数（心情只有
此刻的值，没有历史，画不了就不硬画）；画像文字只描述，不评价、不攀比。"""

from __future__ import annotations

import time

from deskling.behavior.bond import BondTracker
from deskling.behavior.portrait import HALF_YEAR_DAYS, build, portrait_lines
from deskling.behavior.stats import CompanionStats, DayStat
from deskling.ui.portrait import PortraitDialog


def at(year, month, day, hour=12):
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


TODAY = at(2027, 5, 6)
FIRST = "2026-11-06"  # 窗口的第一天（今天往前数 182 天）


def stats_with(**days):
    """几天的陪伴统计：{日子: DayStat 字段}。"""
    stats = CompanionStats()
    for day, fields in days.items():
        stats.days[day] = DayStat(**fields)
    return stats


def bond_with(levels):
    """到过哪几级：{级: 日子}。"""
    tracker = BondTracker()
    tracker.reached = dict(levels)
    return tracker


# ------------------------------------------------------------ 聚合


def test_empty_stats_make_an_all_zero_portrait():
    p = build(CompanionStats(), now=TODAY)
    assert len(p.hour_series) == HALF_YEAR_DAYS
    assert p.hour_series[0][0] == FIRST and p.hour_series[-1][0] == "2027-05-06"
    assert all(hours == 0.0 for _, hours in p.hour_series)
    assert p.together_days == 0 and p.total_hours == 0.0 and p.best_day == ""
    assert all(p.heat_level(day) == 0 for day, _ in p.hour_series)


def test_days_land_on_their_calendar_slot():
    stats = stats_with(
        **{"2027-05-05": {"seconds": 3 * 3600.0}, "2027-04-01": {"seconds": 30 * 60.0}}
    )
    p = build(stats, now=TODAY)
    assert dict(p.hour_series)["2027-05-05"] == 3.0
    assert dict(p.hour_series)["2027-04-01"] == 0.5
    assert p.together_days == 2 and p.total_hours == 3.5
    assert p.best_day == "2027-05-05" and p.best_hours == 3.0


def test_saved_stats_are_dicts_and_they_count_too():
    """存盘读回来 days 里的值是字典，照样认（运行时是 DayStat 对象）。"""
    stats = CompanionStats()
    stats.days["2027-05-05"] = {
        "seconds": 7200.0,
        "pats": 12,
        "chats": 3,
        "feeds": 1,
        "night": 1800.0,
    }
    p = build(stats, now=TODAY)
    assert dict(p.hour_series)["2027-05-05"] == 2.0
    assert dict(p.touch_series)["2027-05-05"] == 16
    assert p.pats == 12 and p.chats == 3 and p.feeds == 1
    assert p.night_hours == 0.5


def test_heat_levels_and_touches():
    stats = stats_with(
        **{
            "2027-05-01": {"seconds": 0.0},
            "2027-05-02": {"seconds": 0.5 * 3600.0},
            "2027-05-03": {"seconds": 2 * 3600.0},
            "2027-05-04": {"seconds": 5 * 3600.0, "pats": 9},
        }
    )
    p = build(stats, now=TODAY)
    assert p.heat_level("2027-05-01") == 0
    assert p.heat_level("2027-05-02") == 1
    assert p.heat_level("2027-05-03") == 2
    assert p.heat_level("2027-05-04") == 3
    assert dict(p.touch_series)["2027-05-04"] == 9


def test_level_marks_only_from_the_window():
    reached = bond_with({1: "2026-01-01", 2: FIRST, 3: "2027-05-01", 4: "2027-06-01"})
    p = build(CompanionStats(), now=TODAY, bond_reached=reached.reached)
    marks = dict(p.level_marks)
    assert marks == {2: FIRST, 3: "2027-05-01"}, "窗口前的和窗口后的都不算"


# ------------------------------------------------------------ 画像文字


def test_lines_describe_and_never_judge():
    stats = stats_with(
        **{
            "2027-05-05": {
                "seconds": 5 * 3600.0,
                "pats": 30,
                "chats": 6,
                "feeds": 2,
                "night": 2 * 3600.0,
            },
            "2027-05-04": {"seconds": 2 * 3600.0, "pomodoros": 3},
        }
    )
    reached = bond_with({2: "2027-04-10"})
    p = build(stats, now=TODAY, bond_reached=reached.reached)
    text = "\n".join(portrait_lines(p, pet_name="皮皮"))
    assert "皮皮眼里的你们" in text or "这是皮皮" in text
    assert "2" in text and "7.0" in text, "待在一起的天数和陪着的小时都在句子里"
    assert "5月5日" in text and "5.0" in text, "陪得最久的那天写着日子和小时"
    assert "30" in text and "6" in text and "2" in text
    assert "3" in text and "2.0" in text, "番茄钟和夜里的小时也在"
    assert "第 2 级" in text
    for word in ("比", "棒", "厉害", "超过", "落后"):
        assert word not in text, f"画像不评价不攀比，不该出现「{word}」"


def test_empty_portrait_says_one_calm_line():
    p = build(CompanionStats(), now=TODAY)
    text = "\n".join(portrait_lines(p))
    assert text.count("\n") == 0 or "不急" in text


def test_lines_use_the_default_name_when_there_is_none():
    stats = stats_with(**{"2027-05-05": {"seconds": 3600.0}})
    p2 = build(stats, now=TODAY)
    text = "\n".join(portrait_lines(p2))
    assert "它" in text


# ------------------------------------------------------------ 窗口


def test_the_dialog_shows_an_empty_page_and_a_real_one(qtbot):
    dialog = PortraitDialog("皮皮")
    qtbot.addWidget(dialog)
    dialog.set_portrait(build(CompanionStats(), now=TODAY))
    assert dialog._title.text() == "皮皮眼里的你"
    assert "不急" in dialog._body.itemAt(0).widget().text()

    stats = stats_with(**{"2027-05-05": {"seconds": 5 * 3600.0, "pats": 30}})
    reached = bond_with({2: "2027-04-10"})
    dialog.set_portrait(build(stats, now=TODAY, bond_reached=reached.reached))
    intro = dialog._body.itemAt(0).widget().text()
    assert "5月5日" in intro and "不急" not in intro
    heat = dialog.findChildren(_heat_type())
    assert heat, "热力图画出来了"
    curves = dialog.findChildren(_curve_type())
    assert curves, "动手次数的曲线也在（旧的那份还没删净，有就是有）"
    dialog.close()


def _heat_type():
    from deskling.ui.portrait import _Heat

    return _Heat


def _curve_type():
    from deskling.ui.portrait import _Curve

    return _Curve

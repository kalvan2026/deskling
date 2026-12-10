"""陪伴周报的卡片：记得的瞬间怎么挑、卡片上的每个数字都有来源、导出成图。

数字全部来自陪伴统计和羁绊里早就记下的数；导出是用户自己点的那一下，存本地 PNG。
"""

from __future__ import annotations

import time

from deskling.behavior.bond import BondTracker
from deskling.behavior.personality import Personality
from deskling.behavior.report import MOMENT_PATS_MIN, summarize
from deskling.behavior.stats import CompanionStats, DayStat
from deskling.ui.report import (
    WeeklyReportDialog,
    card_text,
    day_name,
    save_weekly_card,
)

MONDAY = time.mktime((2027, 3, 15, 10, 0, 0, 0, 0, -1))  # 周一上午；上一周是 03-08 到 03-14


def _day(day, hour=10, month=3):
    return time.mktime((2027, month, day, hour, 0, 0, 0, 0, -1))


def _stats(**counts):
    """上一周（03-08 起）待了三天，每天的互动次数写在 ``counts``（三天都一样）。"""
    stats = CompanionStats()
    for n in range(3):
        day = time.strftime("%Y-%m-%d", time.localtime(_day(8 + n, 23)))
        stats.days[day] = DayStat(seconds=4 * 3600.0, **counts)
    return stats


def _report(stats, bond=None, traits=()):
    bond = bond or BondTracker()
    personality = Personality()
    if traits:
        personality.axes = dict.fromkeys(  # 摆出明显偏向，脾气才显出来
            personality.axes.keys(), (0.9 if "clingy" in traits else 0.5)
        )
        personality.settle(stats, _day(15, 23))
    return summarize(stats, bond, personality, MONDAY)


# ---------------------------------------------------------------- 记得的瞬间
class TestMoment:
    def test_a_level_reached_that_week_is_the_moment(self):
        """这周升了级：瞬间写升级，别的都不看。"""
        bond = BondTracker()
        bond.note_level(2, _day(10, 12))  # 上一周里的某一天到了第 2 级
        report = _report(_stats(pats=9), bond=bond)
        assert report is not None
        assert report.moment == ("level", "", 2)

    def test_the_busiest_day_is_the_moment(self):
        """没升级：挑番茄钟最多的那一天、或被摸最多的那一天。"""
        stats = CompanionStats()
        stats.days["2027-03-09"] = DayStat(seconds=4 * 3600.0, pats=2)
        stats.days["2027-03-11"] = DayStat(seconds=4 * 3600.0, pomodoros=3)
        report = _report(stats)
        assert report.moment == ("focus", "2027-03-11", 3)

    def test_many_pats_in_one_day_is_the_moment(self):
        """番茄钟没开张、被摸得多：挑被摸最多的那天。三两下不算（那是日常）。"""
        stats = CompanionStats()
        stats.days["2027-03-10"] = DayStat(seconds=4 * 3600.0, pats=MOMENT_PATS_MIN + 2)
        stats.days["2027-03-11"] = DayStat(seconds=4 * 3600.0, pats=2)
        report = _report(stats)
        assert report.moment == ("pats", "2027-03-10", MOMENT_PATS_MIN + 2)

    def test_a_quiet_week_has_no_moment(self):
        """平平的一周：卡上那一行不写。"""
        report = _report(_stats(chats=1))
        assert report is not None
        assert report.moment[0] == ""


# ---------------------------------------------------------------- 卡片上的字
class TestCardText:
    def test_every_number_comes_from_the_report(self):
        """卡上的每个数字都能在 WeeklyReport 的字段里找到：一个不多，一个不少。"""
        stats = CompanionStats()
        stats.days["2027-03-09"] = DayStat(seconds=3 * 3600.0, pats=7, chats=4, pomodoros=2)
        stats.days["2027-03-11"] = DayStat(seconds=5 * 3600.0, feeds=3)
        report = _report(stats)
        assert report is not None
        heading, lines = card_text(report, "奶油猫", lang="zh")
        body = heading + "\n".join(lines)
        assert f"{report.week} 那一周" in body
        assert f"在一起 {report.days} 天" in body and report.days == 2
        assert f"安静陪着 {report.hours} 小时" in body
        assert f"被摸了 {report.pats} 下" in body and report.pats == 7
        assert f"聊了 {report.chats} 句" in body and report.chats == 4
        assert f"专注了 {report.pomodoros} 个番茄钟" in body and report.pomodoros == 2
        assert f"喂了 {report.feeds} 口" in body and report.feeds == 3

    def test_english_card(self):
        report = _report(_stats(pats=2, chats=1))
        heading, lines = card_text(report, "Mochi", lang="en")
        body = heading + "\n".join(lines)
        assert f"week of {report.week}" in body
        assert "days together" in body

    def test_day_name_and_traits(self):
        assert day_name("2027-03-10", "zh") == "周三"
        assert day_name("2027-03-10", "en") == "Wednesday"
        assert day_name("不是日期", "zh") == "不是日期"
        report = _report(_stats(pats=30))
        moment = card_text(report, "奶油猫", lang="zh")[1]
        assert any("记得那天" in line for line in moment), moment


# ---------------------------------------------------------------- 导出与窗口
def test_saves_a_local_png(qtbot, tmp_path):
    """存出去的是一张真 PNG（2 倍原图），发出去才清楚。"""
    report = _report(_stats(pats=9, pomodoros=2, chats=3))
    out = tmp_path / "weekly.png"
    assert save_weekly_card(out, report, "奶油猫", lang="zh")
    assert out.is_file() and out.stat().st_size > 100


def test_the_dialog_shows_and_saves(qtbot, tmp_path):
    report = _report(_stats(pats=9))
    dialog = WeeklyReportDialog(report, "奶油猫", lang="zh", save_dir=tmp_path)
    qtbot.addWidget(dialog)
    out = tmp_path / "weekly-dialog.png"
    assert dialog.save_image(out) == out
    assert out.is_file()
    assert dialog.windowTitle() == "陪伴周报"


def test_app_brings_the_card_up_when_the_report_comes_out(silent_app, qtbot):
    """小报从 sim 递出来时，应用层把卡片摆上屏幕（没有报告就不摆）。"""
    from deskling.behavior.report import WeeklyReport

    app = silent_app()
    report = WeeklyReport(
        week="2027-03-08",
        days=3,
        hours=12.0,
        pats=9,
        chats=4,
        pomodoros=2,
        feeds=1,
        level=3,
        rose=(),
        traits=(),
        moment=("focus", "2027-03-11", 2),
    )
    app.bus.emit("pet.weekly_report", MONDAY, report=report)
    assert app._report_dialog is not None and app._report_dialog.isVisible()
    app.bus.emit("pet.weekly_report", MONDAY, report=None)
    assert app._report_dialog is not None  # 旧的还开着：没有新的就不动它

"""每周一张的小报：上一周你们处得怎么样。什么时候出、什么时候不出、出了怎么记。"""

from __future__ import annotations

import random
import time

import pytest

from deskling.behavior.bond import LEVELS, BondTracker
from deskling.behavior.lines import shared_lines
from deskling.behavior.personality import Personality
from deskling.behavior.report import KEPT_WEEKS, MIN_DAYS, last_week, summarize, take_weekly
from deskling.behavior.sim import BUBBLE_AREA, Bounds, PetSim
from deskling.behavior.stats import CompanionStats, DayStat
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus

BOUNDS = Bounds(0, 1920, 1080)
STEP = 0.07
MONDAY = time.mktime((2027, 3, 15, 10, 0, 0, 0, 0, -1))  # 周一上午；上一周是 03-08 到 03-14


def _day(day, hour=10, month=3):
    return time.mktime((2027, month, day, hour, 0, 0, 0, 0, -1))


def _week(seconds=(4 * 3600.0, 4 * 3600.0, 4 * 3600.0), **counts):
    """上一周（从 03-08 周一起）待了 ``seconds`` 里那么几天，每天的互动次数写在 ``counts``。"""
    stats = CompanionStats()
    for n, sec in enumerate(seconds):
        day = time.strftime("%Y-%m-%d", time.localtime(_day(8 + n, 23)))
        stats.days[day] = DayStat(seconds=sec, **counts)
    return stats


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Stage:
    def __init__(self) -> None:
        self.said: list = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def call(self) -> None:
        pass


def _pet(now=MONDAY, cfg=None):
    """周一上午的一只猫，站在屏幕中间发着呆。记下每一句话和每一个事件。"""
    clk = Clock(now)
    stage = Stage()
    bus = EventBus()
    events = []
    bus.subscribe("pet.weekly_report", lambda ev: events.append(ev))
    sim = PetSim(
        "cat",
        "f",
        True,
        sink=stage,
        bus=bus,
        rng=random.Random(7),
        clock=clk,
        config=config_from_dict(cfg or {}, env={}),
    )
    sim.PAUSE_CHANCE = 0.0
    sim.place_at(960, BOUNDS.bottom + 1)
    sim.set_state("idle", 3600)
    return sim, clk, stage, events


def _report_words(stage) -> list:
    words = set(shared_lines("zh").report)
    return [text for text in stage.said if text in words]


def run(sim, clock, seconds, idle=0.0):
    for _ in range(int(seconds / STEP)):
        clock.advance(STEP)
        sim.step(clock(), BOUNDS, idle)


# ---------------------------------------------------------------- 算上一周
@pytest.mark.parametrize(
    "now, week",
    [
        (_day(15, 0, 3), ("2027-03-08", "2027-03-15")),  # 周一刚过零点
        (_day(17, 10, 3), ("2027-03-08", "2027-03-15")),  # 周三
        (_day(21, 23, 3), ("2027-03-08", "2027-03-15")),  # 周日夜里还算是这一周
        (_day(15, 7, 3), ("2027-03-08", "2027-03-15")),  # 周一早上
        (_day(1, 9, 4), ("2027-03-22", "2027-03-29")),  # 跨月（这天是周四）
        (_day(5, 9, 4), ("2027-03-29", "2027-04-05")),  # 跨月（周一）
        (_day(4, 9, 1), ("2026-12-28", "2027-01-04")),  # 跨年（周一）
    ],
)
def test_last_week_is_monday_to_sunday(now, week):
    assert last_week(now) == week


def test_a_week_with_a_few_days_together_is_worth_a_report():
    bond = BondTracker(points=LEVELS[1].threshold)
    bond.note_level(2, _day(9, 11))
    report = summarize(
        _week((3600.0, 7200.0, 1800.0), pats=2, chats=1),
        bond,
        Personality({"clingy": 0.25}),
        MONDAY,
    )
    assert report.week == "2027-03-08"
    assert (report.days, report.hours) == (3, 3.5)
    assert (report.pats, report.chats, report.pomodoros, report.feeds) == (6, 3, 0, 0)
    assert report.level == 2 and report.rose == (2,)
    assert report.traits == ("clingy",)


def test_a_week_without_enough_days_together_is_left_alone():
    bond = BondTracker()
    one_day = _week((3600.0, 0.0, 0.0))
    assert summarize(one_day, bond, Personality(), MONDAY) is None, "只见过一天：没什么可报的"
    quiet = _week((3600.0, 0.0, 0.0))
    quiet.days["2027-03-10"] = DayStat()  # 那天开着电脑但没陪着
    assert summarize(quiet, bond, Personality(), MONDAY) is None
    assert MIN_DAYS == 2
    only_pats = _week((0.0, 0.0), pats=0)
    only_pats.days["2027-03-09"] = DayStat(pats=3)  # 没陪多久，但摸了它
    only_pats.days["2027-03-11"] = DayStat(chats=1)
    assert summarize(only_pats, bond, Personality(), MONDAY).days == 2, "摸过、聊过也算在一起"


def test_other_weeks_do_not_count():
    stats = _week((3600.0, 3600.0, 3600.0))
    bond, pet = BondTracker(points=2100), Personality()
    # 这一周的几天和上上周的几天都不少
    for key in ("2027-03-01", "2027-03-16", "2027-03-21"):
        stats.days[key] = DayStat(seconds=9 * 3600.0)
    report = summarize(stats, bond, pet, MONDAY)
    assert (report.days, report.hours) == (3, 3.0), "只算上一周（周一到周日）"
    stats.days = {k: v for k, v in stats.days.items() if k >= "2027-03-15"}
    assert summarize(stats, bond, pet, MONDAY) is None


# ---------------------------------------------------------------- 一周只出一次
def test_one_report_a_week_and_it_is_written_down():
    stats = _week()
    bond, pet = BondTracker(), Personality()
    first = take_weekly(stats, bond, pet, MONDAY)
    assert first is not None and first.week == "2027-03-08"
    assert stats.shown_weeks == ("2027-03-08",)
    for hours in (3, 30, 100):
        assert take_weekly(stats, bond, pet, MONDAY + hours * 3600) is None, "这一周不再出"
    stats.days["2027-03-17"] = DayStat(seconds=3600.0)  # 新的一周也见了面
    stats.days["2027-03-18"] = DayStat(seconds=3600.0)
    assert take_weekly(stats, bond, pet, _day(22, 9)) is not None, "下一周又能出"
    assert stats.shown_weeks == ("2027-03-08", "2027-03-15")


def test_a_quiet_week_is_not_written_down_so_it_can_still_come_later():
    stats = _week((3600.0,))
    assert take_weekly(stats, BondTracker(), Personality(), MONDAY) is None
    assert stats.shown_weeks == ()
    stats.days["2027-03-10"] = DayStat(seconds=3600.0)  # 记录补上了
    assert take_weekly(stats, BondTracker(), Personality(), MONDAY + 3600) is not None


def test_only_the_most_recent_weeks_are_remembered():
    stats = CompanionStats()
    assert KEPT_WEEKS == 8
    stats.shown_weeks = tuple(f"2000-01-{n:02d}" for n in range(1, 12))
    stats.days.update(_week().days)
    assert take_weekly(stats, BondTracker(), Personality(), MONDAY) is not None
    assert stats.shown_weeks[-1] == "2027-03-08" and len(stats.shown_weeks) == KEPT_WEEKS


def test_it_survives_the_save_file():
    stats = _week()
    take_weekly(stats, BondTracker(), Personality(), MONDAY)
    again = CompanionStats.from_dict(stats.to_dict())
    assert again.shown_weeks == ("2027-03-08",)
    assert take_weekly(again, BondTracker(), Personality(), MONDAY + 60) is None
    for junk in (None, "x", {"shown_weeks": "abc"}, {"shown_weeks": [1, None]}):
        assert CompanionStats.from_dict(junk).shown_weeks == ()


# ---------------------------------------------------------------- 落到桌宠身上
def test_on_a_new_week_it_brings_the_report_out_once():
    sim, clk, stage, events = _pet()
    sim.stats.days["2027-03-09"] = DayStat(seconds=4 * 3600.0, pats=2)
    sim.stats.days["2027-03-11"] = DayStat(seconds=4 * 3600.0, chats=1)
    run(sim, clk, 10)
    assert events == [], "不急：隔一分钟才看一眼"
    run(sim, clk, 600)
    (event,) = events
    report = event.data["report"]
    assert (report.days, report.pats, report.chats, report.level) == (2, 2, 1, 1)
    assert report.rose == () and report.traits == ()
    said = _report_words(stage)
    assert len(said) == 1, "说了一句，就一句"
    assert sim.progress_dirty, "出过了要存盘，重启不会重出"
    assert sim.stats.to_dict()["shown_weeks"] == ["2027-03-08"]
    run(sim, clk, 600)
    assert len(events) == 1, "一周只出一次"


def test_a_week_without_enough_days_brings_nothing_and_says_nothing():
    sim, clk, stage, events = _pet()
    sim.stats.days["2027-03-09"] = DayStat(seconds=4 * 3600.0)
    run(sim, clk, 400)
    assert events == [] and not _report_words(stage), "不出，也不提"
    assert sim.stats.shown_weeks == ()


def test_switched_off_nothing_comes_out():
    sim, clk, stage, events = _pet(cfg={"behavior": {"weekly_report": False}})
    sim.stats.days["2027-03-09"] = DayStat(seconds=4 * 3600.0)
    sim.stats.days["2027-03-10"] = DayStat(seconds=4 * 3600.0)
    sim._weekly_report = False
    run(sim, clk, 400)
    assert events == [] and not _report_words(stage) and sim.stats.shown_weeks == ()
    sim._weekly_report = True  # 设置里又打开了
    run(sim, clk, 400)
    assert len(events) == 1


@pytest.mark.parametrize("how", ["away", "focus", "quiet_hours", "bedtime", "asleep"])
def test_it_waits_until_you_are_there_and_it_is_free(how):
    sim, clk, stage, events = _pet(now=_day(20, 1) if how == "bedtime" else MONDAY)
    sim.stats.days["2027-03-09"] = DayStat(seconds=4 * 3600.0)
    sim.stats.days["2027-03-10"] = DayStat(seconds=4 * 3600.0)
    idle = 900.0 if how == "away" else 0.0
    if how == "focus":
        sim.set_focus_manual(True, clk.now)
    if how == "quiet_hours":
        sim.apply_config(
            config_from_dict(
                {"behavior": {"quiet_hours_start": "00:00", "quiet_hours_end": "23:59"}}, env={}
            )
        )
    if how == "asleep":
        sim.set_state("sleep", 3600.0, "nap", clk.now, announce=False)  # 睡着呢
    run(sim, clk, 200, idle=idle)
    assert events == [], how
    # 你回来了、忙完了、免打扰关了、夜过去了、睡醒了：这才拿出来
    idle = 0.0
    if how == "focus":
        sim.set_focus_manual(False, clk.now)
    elif how in ("quiet_hours", "bedtime"):
        sim.apply_config(config_from_dict({}, env={}))
        if how == "bedtime":
            sim.policy.config.bedtime_enabled = False  # 这一觉不用它劝你睡
    elif how == "asleep":
        assert sim.pat(66, BUBBLE_AREA + 10, now=clk.now)  # 摸醒了
    run(sim, clk, 400, idle=idle)
    assert len(events) == 1, how


def test_the_report_draws_no_main_random_numbers():
    class NoDice:
        def __getattr__(self, name):
            raise AssertionError(f"拿小报不该动主随机流，动了 {name}")

    sim, clk, stage, events = _pet()
    sim.stats.days["2027-03-09"] = DayStat(seconds=4 * 3600.0)
    sim.stats.days["2027-03-10"] = DayStat(seconds=4 * 3600.0)
    run(sim, clk, 65)
    assert len(events) == 1
    sim._rng = NoDice()
    sim._report_probe = 0.0
    sim._report_tick(clk.now, lambda: 0.0)


def test_clearing_the_stats_leaves_nothing_to_report():
    sim, clk, stage, events = _pet()
    sim.stats.days["2027-03-09"] = DayStat(seconds=4 * 3600.0)
    sim.stats.days["2027-03-10"] = DayStat(seconds=4 * 3600.0)
    run(sim, clk, 400)
    assert len(events) == 1
    sim.forget_data(("stats",))
    assert sim.stats.shown_weeks == () and sim.stats.days == {}

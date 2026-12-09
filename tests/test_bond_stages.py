"""关系阶段：每一级有它自己的话和门槛；阶段只升不降；性格的节奏跟着关系走。

台词在 ``resources/lines/shared.json`` 的 ``stages`` 一节，按等级号分栏（初遇没有）。
"""

from __future__ import annotations

import random
import time

from deskling import app as app_module
from deskling.behavior.bond import (
    CHASE_MIN_BOND,
    DREAM_MIN_BOND,
    LEVELS,
    PACE_DAYS,
    BondTracker,
    level_for,
    pace_days,
)
from deskling.behavior.idle_actions import FRIEND_ACTIONS, IDLE_ACTIONS, IdleActionScheduler
from deskling.behavior.lines import shared_lines
from deskling.behavior.personality import CLEAR_AT, MAX_OFFSET, Personality
from deskling.behavior.respond import KIND_REACT
from deskling.behavior.sim import BUBBLE_AREA, Bounds, PetSim
from deskling.behavior.stats import DayStat
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus

BOUNDS = Bounds(0, 1919, 1079)
STAGES = range(2, len(LEVELS) + 1)


def _at(day, hour=15):
    return time.mktime((2027, 3, day, hour, 0, 0, 0, 0, -1))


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


class Counting:
    """包住一个随机流，数它被抽了几次。"""

    def __init__(self, seed: int) -> None:
        self._rng = random.Random(seed)
        self.calls = 0

    def __getattr__(self, name: str):
        fn = getattr(self._rng, name)
        if not callable(fn):
            return fn

        def wrapped(*args, **kwargs):
            self.calls += 1
            return fn(*args, **kwargs)

        return wrapped


def _pet(day: int = 10, **state):
    """一只闲着的猫猫（2027 年 3 月 ``day`` 日下午）。``state`` 原样传给 PetSim。"""
    clk = Clock(_at(day))
    stage = Stage()
    sim = PetSim(
        sink=stage,
        bus=EventBus(),
        rng=random.Random(3),
        clock=clk,
        config=config_from_dict(
            {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}, env={}
        ),
        **state,
    )
    sim.set_state("idle", duration=600.0)
    sim.MOOD_LINE_CHANCE = 0.0  # 心情台词不参与：只看闲逛的那几句换没换
    sim.lines[:] = ["随便看看"]  # 闲逛只有这一句：换没换一眼就看得出
    return sim, clk, stage


def _speak(sim, times: int) -> list:
    out = []
    for _ in range(times):
        sim.speak_random(KIND_REACT)
        out.append(sim._last_spoken)
    return out


def _cjk(text: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in text)


def _idle_actions(close: bool) -> set:
    """发呆很多回，记下抽到过哪些小动作。"""
    sched = IdleActionScheduler(rng=random.Random(11))
    seen = set()
    now = 1000.0
    for _ in range(600):
        sched.tick("walk", now)  # 先走两步，再停下来发呆
        sched.tick("idle", now, (), close)
        _, started = sched.tick("idle", now + 1.0, (), close)
        if started:
            seen.add(started)
        now += 10.0
    return seen


# ---------------------------------------------------------------- 每一级有自己的话
def test_a_fresh_pet_has_no_stage_words_and_draws_no_random_numbers():
    sim, clk, stage = _pet()
    assert sim.bond.level.level == 1 and sim._stage_pool() == ()
    sim._vrng = Counting(5)
    sim.STAGE_LINE_CHANCE = 1.0  # 概率拉满，也换不出别的
    assert _speak(sim, 40) == ["随便看看"] * 40
    assert sim._vrng.calls == 0, "刚认识：连随机数都不抽，别处的随机不受影响"


def test_every_stage_has_its_own_short_clean_words_in_both_languages():
    chinese, english = shared_lines("zh"), shared_lines("en")
    everything = []
    for level in STAGES:
        words = chinese.stage_lines(level)
        assert len(words) >= 4 and len(set(words)) == len(words), level
        assert all(0 < len(word) <= 14 for word in words), (level, "不超过 14 个字")
        translated = english.stage_lines(level)
        assert len(translated) == len(words), (level, "中英一句对一句")
        assert all(0 < len(word) <= 40 and not _cjk(word) for word in translated), level
        everything.extend(words)
    assert len(everything) == len(set(everything)), "各级的话互不重复：升一级，话风真的变了"
    for lang in ("zh", "en"):
        assert shared_lines(lang).stage_lines(1) == (), "初遇：还没有阶段话"
        assert shared_lines(lang).stage_lines(len(LEVELS) + 1) == ()


def test_once_it_knows_you_it_sometimes_speaks_like_this_stage():
    sim, clk, stage = _pet(bond={"points": 600})
    assert sim.bond.level.level == 2
    pool = set(shared_lines("zh").stage_lines(2))
    assert {"我梦见你了，真的", "你的键盘声，我认得"} <= pool, "眼熟：说起梦、说起今天认得的事"
    sim.STAGE_LINE_CHANCE = 1.0
    said = _speak(sim, 12)
    assert set(said) <= pool, "换出来的都是这个阶段才会说的"
    assert all(a != b for a, b in zip(said, said[1:])), "不连着说同一句"

    sim._vrng = random.Random(2027)
    sim.STAGE_LINE_CHANCE = 0.25  # 默认的概率
    said = _speak(sim, 400)
    swapped = [line for line in said if line in pool]
    assert set(said) - pool == {"随便看看"}
    assert 0.18 <= len(swapped) / len(said) <= 0.32, "默认四分之一：偶尔，不是句句"


def test_the_words_follow_the_stage_it_is_at_right_now():
    sim, clk, stage = _pet(bond={"points": LEVELS[2].threshold - 1})
    assert set(sim._stage_pool()) == set(shared_lines("zh").stage_lines(2))
    sim.bond.points = LEVELS[2].threshold
    assert set(sim._stage_pool()) == set(shared_lines("zh").stage_lines(3))
    assert "追只蝴蝶给你看" in sim._stage_pool()


def test_an_english_pet_speaks_the_english_stage_words():
    sim, clk, stage = _pet(bond={"points": LEVELS[3].threshold})
    sim.set_language("en", force=True)
    sim.STAGE_LINE_CHANCE = 1.0
    pool = set(shared_lines("en").stage_lines(4))
    assert {"Old pal, I'm right here", "Being with you feels safe"} <= pool
    said = _speak(sim, 12)
    assert set(said) <= pool and not any(_cjk(line) for line in said)


def test_stage_words_come_first_and_temper_words_second():
    sim, clk, stage = _pet(bond={"points": 600}, personality={"lively": 0.25})
    sim._vrng = random.Random(7)
    stage_pool = set(shared_lines("zh").stage_lines(2))
    temper_pool = set(sim._trait_pool())
    said = _speak(sim, 600)
    assert set(said) <= stage_pool | temper_pool | {"随便看看"}
    spoken_stage = [line for line in said if line in stage_pool]
    spoken_temper = [line for line in said if line in temper_pool]
    assert len(spoken_stage) > 600 * 0.18, "阶段话占它该占的那一份"
    assert 600 * 0.12 < len(spoken_temper) < 600 * 0.30, "脾气话只分剩下的那一份：两样不抢同一句"


# ---------------------------------------------------------------- 阶段只升不降
def test_each_level_is_remembered_once_and_never_rewritten():
    tracker = BondTracker()
    first = _at(1)
    assert tracker.note_level(1, first) is True
    assert tracker.note_level(1, _at(20)) is False, "一级只记一回"
    assert not tracker.note_level(0, first) and not tracker.note_level(-2, first)
    tracker.points = LEVELS[2].threshold
    assert tracker.note_level(tracker.level.level, _at(9)) is True
    assert tracker.reached == {1: "2027-03-01", 3: "2027-03-09"}
    assert tracker.note_level(3, _at(2)) is False, "时钟往回拨也不改"
    assert tracker.levels_reached_between("2027-03-02", "2027-03-09") == ()
    assert tracker.levels_reached_between("2027-03-02", "2027-03-10") == (3,)
    assert tracker.levels_reached_between("2027-02-01", "2027-04-01") == (1, 3)


def test_reached_levels_survive_the_save_file_and_bad_data_is_dropped():
    tracker = BondTracker(points=7500)
    tracker.note_level(4, _at(12))
    again = BondTracker.from_dict(tracker.to_dict())
    assert again.reached == tracker.reached == {4: "2027-03-12"}
    assert tracker.to_dict()["reached"] == {"4": "2027-03-12"}
    assert "reached" not in BondTracker.from_dict({"points": 600}).to_dict(), "老存档没有这一段"

    mended = BondTracker.from_dict(
        {
            "points": 600,
            "reached": {"x": "2000-01-01", 99: "2000-01-02", 2: None, "4": "2000-01-04"},
        }
    )
    assert mended.reached == {4: "2000-01-04"}, "写坏的不要，别的照留"
    for junk in (None, "x", 7, [], {"reached": [1, 2]}, {"reached": "abc"}):
        assert BondTracker.from_dict(junk).reached == {}


def test_moving_up_is_announced_once_and_a_month_away_changes_nothing():
    sim, clk, stage = _pet(day=1, bond={"points": LEVELS[1].threshold - 1})
    ups = []
    sim._bus.subscribe("pet.bond_level_up", lambda ev: ups.append((ev.at, ev.data["level"])))
    sim.TRAIT_LINE_CHANCE = 0.0
    assert sim.pat(66, BUBBLE_AREA + 10, now=clk())  # 再摸一下就眼熟了
    assert [level for _, level in ups] == [2]
    assert sim.bond.reached == {2: "2027-03-01"}
    before = sim.bond.level
    for _ in range(30 * 24 * 60):  # 主循环照常跑一个月
        clk.advance(60.0)
        sim.step(clk(), BOUNDS, 900.0)  # 你一直不在
    assert sim.bond.level == before and len(ups) == 1, "不降，也不重播"


def test_clearing_the_history_clears_the_stages_too():
    sim, clk, stage = _pet(bond={"points": 7500, "reached": {"4": "2027-03-01"}})
    assert sim.bond.reached
    sim.forget_data(("bond",))
    assert sim.bond.points == 0 and sim.bond.level.level == 1 and sim.bond.reached == {}


# ---------------------------------------------------------------- 每一级的门槛
def test_the_thresholds_live_in_one_place():
    assert DREAM_MIN_BOND == app_module.DREAM_MIN_BOND == 2, "眼熟之后才会做梦"
    assert CHASE_MIN_BOND == 3 == level_for(LEVELS[2].threshold).level, "熟络之后才追蝴蝶"
    assert LEVELS[3].address("zh") == "老搭档", "亲近之后换称呼"


def test_butterflies_are_chased_only_once_it_knows_you():
    assert set(FRIEND_ACTIONS) <= set(IDLE_ACTIONS)
    assert _idle_actions(close=False) == set(IDLE_ACTIONS) - set(FRIEND_ACTIONS)
    assert _idle_actions(close=True) == set(IDLE_ACTIONS)


# ---------------------------------------------------------------- 性格的节奏
def test_temper_settles_a_little_faster_the_longer_you_have_been_together():
    assert PACE_DAYS[:3] == (7.0, 7.0, 7.0), "刚来的那两周和以前一样"
    assert list(PACE_DAYS[3:]) == sorted(PACE_DAYS[3:], reverse=True), "越熟越快"
    for points, days in (
        (0, 7.0),
        (600, 7.0),
        (2100, 7.0),
        (7500, 6.0),
        (18000, 5.5),
        (30000, 5.0),
    ):
        assert pace_days(points) == days, points
    assert pace_days(10**12) == PACE_DAYS[-1] and pace_days(-50) == PACE_DAYS[0], "越界也不崩"
    assert all(MAX_OFFSET / days < CLEAR_AT for days in PACE_DAYS), "哪一级都是一天之内看不出来"


def _settle_once(sim, clk):
    sim.stats.days["2027-03-09"] = DayStat(seconds=8 * 3600.0, chats=40)
    sim.PERSONALITY_TICK_SEC = 0.0
    for _ in range(43):
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, 5.0)
    return sim.personality.value("clingy")


def test_the_pet_settles_by_the_stage_it_is_at():
    def a_pet(points):
        sim, clk, stage = _pet(day=10, bond={"points": points}, personality={"day": "2027-03-09"})
        return sim, clk

    new, clk = a_pet(0)
    close, clk2 = a_pet(LEVELS[3].threshold)
    assert round(_settle_once(new, clk), 6) == round(MAX_OFFSET / 7, 6)
    assert round(_settle_once(close, clk2), 6) == round(MAX_OFFSET / 6, 6), "亲近的它站得更住"
    assert new.personality.pace == 7.0 and close.personality.pace == 6.0
    assert Personality().pace == 7.0, "不存盘：每次启动重新给"


def test_a_day_still_cannot_be_seen_whatever_the_stage():
    for pace in (7.0, 5.0):
        p = Personality({"day": "2027-03-09"})
        p.pace = pace
        stats = type("S", (), {"days": {"2027-03-09": DayStat(seconds=8 * 3600.0, chats=40)}})()
        p.settle(stats, _at(10))
        assert p.traits() == (), "一天之内看不出来"

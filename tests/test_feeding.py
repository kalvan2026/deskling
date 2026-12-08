"""投喂落到行为层：爱吃的、还行的、不爱的各是什么反应，一天最多几口，
什么时候不接这一口；过年那几样照旧由节日表决定。每种角色爱吃的东西不一样，
写「还行」的那几样还看它最近的脾气（傲娇的挑，直率的不装）。
食物表本身在 test_foods.py。"""

from __future__ import annotations

import random
import time

import pytest

from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.foods import EMPTY_FOODS, Food, FoodBook
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.stats import DayStat
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus

BOUNDS = Bounds(0, 1919, 1079)
NO_NAPS = {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}  # 不打盹、不自己睡
A_DAY = 86400.0


def _at(month, day, hour=15, year=2027) -> float:
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


class Stage:
    def __init__(self) -> None:
        self.said: list = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def call(self) -> None:
        pass


def make(now: float = None, character: str = "cat", **kwargs):
    clk = Clock(now if now is not None else _at(3, 3))
    stage = Stage()
    kwargs.setdefault("foods", FoodBook.load(None))  # 内置的那张表
    sim = PetSim(
        character,
        sink=stage,
        bus=EventBus(),
        rng=random.Random(11),
        clock=clk,
        config=config_from_dict(NO_NAPS, env={}),
        festivals=FestivalEngine(enabled=True),
        **kwargs,
    )
    sim.set_state("idle", duration=600.0)
    return sim, clk, stage


def lines_for(sim, taste: str, trait: str = "") -> tuple:
    return sim._feed_lines(taste, trait)


def bites(sim) -> int:
    """今天吃了几口（陪伴统计里记的那个数）。"""
    from deskling.behavior.stats import day_key

    return sim.stats.days.get(day_key(sim._now), DayStat()).feeds


def fed_today(sim) -> int:
    """它自己数的今天吃了几口（不存盘）。"""
    return sim._fed_today(sim._now)


# ---------------------------------------------------------------- 三种口味
@pytest.mark.parametrize(
    "food,taste,hearts,pose",
    [
        ("dried_fish", "love", 5, "eat"),
        ("freeze_dried", "ok", 3, "eat"),
        ("lemon", "no", 0, "shake"),
    ],
)
def test_each_taste_gets_its_own_reaction(food, taste, hearts, pose):
    sim, clk, stage = make()
    before = sim.bond.points
    assert sim.feed(food, clk()) is True
    assert len(sim.hearts) == hearts, taste
    assert sim.overlay == pose, taste
    assert stage.said[-1] in lines_for(sim, taste), (taste, stage.said[-1])
    assert sim.bond.points == before + (0 if taste == "no" else 3), "不爱吃的不记羁绊"
    assert bites(sim) == 1 and sim.progress_dirty


def test_the_same_food_is_loved_by_one_and_refused_by_another():
    cat, clk, stage = make()
    assert cat.feed("worm", clk()) is False, "小虫子不在猫的菜单上"
    duck, clk, stage = make(character="duck")
    assert duck.feed("worm", clk()) is True and len(duck.hearts) == 5
    assert duck.feed("dried_fish", clk()) is False, "小鱼干也不在小黄鸭的菜单上"
    penguin, clk, stage = make(character="penguin")
    assert penguin.feed("fish", clk()) is True and penguin.overlay == "eat"


def test_a_bite_you_did_not_order_is_simply_ignored():
    sim, clk, stage = make()
    before = sim.bond.points
    assert sim.feed("pizza", clk()) is False
    assert sim.feed("", clk()) is False and sim.feed(None, clk()) is False
    assert sim.hearts == [] and stage.said == [] and sim.bond.points == before
    assert bites(sim) == 0 and sim.can_feed()


def test_without_a_food_table_only_the_festival_dinner_is_on_the_menu():
    sim, clk, stage = make(foods=None)
    assert sim.foods is EMPTY_FOODS
    assert sim.feed("dried_fish", clk()) is False
    assert sim.can_feed()  # 过年那几样还喂得了
    sim, clk, stage = make(foods=FoodBook({"cat": {"snack": Food("snack", like="love")}}))
    assert sim.feed("snack", clk()) is True and len(sim.hearts) == 5, "给一张搭好的表就照表吃"
    assert sim.feed("dried_fish", clk()) is False, "换了表就只认这张表里的"
    # 表里的值不是食物、或者干脆给了个别的东西：不让它到嘴里才炸
    for odd in ([1, 2], {"cat": {"fish": {"like": "love"}}}, {"cat": {"fish": None}}):
        assert make(foods=odd)[0].feed("fish", clk()) is False, odd


# ---------------------------------------------------------------- 脾气改口味
PICKY, HONEST = {"tsundere": 0.25}, {"tsundere": -0.25}  # 傲娇 / 有话直说


def test_a_picky_one_turns_up_its_beak_at_the_so_so_bites():
    sim, clk, stage = make(personality=PICKY)
    before = sim.bond.points
    assert sim.feed("freeze_dried", clk()) is True
    assert sim.overlay == "shake" and sim.hearts == [], "还行的冻干：咬一口就摇头"
    assert sim.bond.points == before and bites(sim) == 1, "咬过了算一口，只是不记羁绊"
    assert stage.said[-1] in lines_for(sim, "no", "tsundere")
    assert {"哼，这个凑合喵", "嘴挑的时候，见谅"} <= set(lines_for(sim, "no", "tsundere")), (
        "点明是脾气"
    )
    assert sim.feed("dried_fish", clk()) is True and len(sim.hearts) == 5, "最爱吃的小鱼干照旧"
    assert sim.feed("lemon", clk()) is True and sim.overlay == "shake", "柠檬照旧不吃"


def test_a_straightforward_one_eats_the_so_so_bites_with_relish():
    sim, clk, stage = make(personality=HONEST)
    before = sim.bond.points
    assert sim.feed("freeze_dried", clk()) is True
    assert sim.overlay == "eat" and len(sim.hearts) == 5, "还行的冻干也吃得香"
    assert sim.bond.points == before + 3 and bites(sim) == 1
    assert stage.said[-1] in lines_for(sim, "love", "direct")
    assert "不装了，这个好吃喵" in lines_for(sim, "love", "direct"), "点明是脾气"
    assert sim.feed("lemon", clk()) is True and sim.overlay == "shake", "直率不是不挑：柠檬照旧"


def test_an_english_pet_says_it_in_english():
    sim, clk, stage = make(personality=HONEST)
    sim.set_language("en", force=True)
    assert sim.feed("freeze_dried", clk()) is True and len(sim.hearts) == 5
    pool = lines_for(sim, "love", "direct")
    assert "No pretending: this is good, meow" in pool and stage.said[-1] in pool
    assert all(not any("一" <= ch <= "鿿" for ch in line) for line in pool), "不漏中文"


def test_turning_it_back_to_default_turns_its_taste_back():
    sim, clk, stage = make(personality=HONEST)
    assert sim.feed("freeze_dried", clk()) is True and len(sim.hearts) == 5
    assert sim.personality.reset() is True
    sim.hearts.clear()
    assert sim.feed("freeze_dried", clk()) is True
    assert len(sim.hearts) == 3 and stage.said[-1] in lines_for(sim, "ok"), "调回默认：立即恢复"


def test_with_no_special_words_it_just_says_whether_it_likes_it(monkeypatch):
    """没给这种脾气写专门的话（旧的台词文件、别人的角色）：按这一口的口味说。"""
    from dataclasses import replace

    from deskling.behavior import lines as lines_mod

    bare = lines_mod.SharedLines(timed={}, mood={}, bond={}, bye=(), feed={"no": ["这个不吃"]})
    monkeypatch.setattr(lines_mod, "_shared_cache", {"zh": bare, "en": bare})
    old = {"love": ["好吃"], "ok": ["还行"], "no": ["猫不吃这个"]}
    picky, clk, stage = make(personality=PICKY)
    picky._local = replace(picky._local, feed=old)
    assert picky._feed_lines("no", "tsundere") == ("猫不吃这个", "这个不吃")
    picky.feed("freeze_dried", clk())
    assert stage.said[-1] in picky._feed_lines("no"), "没写专门的话：照口味说"
    straight, clk, stage = make(personality=HONEST)
    straight._local = replace(straight._local, feed=old)
    assert straight._feed_lines("love", "direct") == ("好吃",)
    assert straight._feed_lines("ok", "direct") == ("还行",), "没改口味就不看脾气"


def test_a_character_from_a_pack_is_picky_or_not_the_same_way():
    """资源包带来的角色吃大家都吃的那几样（都写「还行」），脾气照样管用。"""
    sim, clk, stage = make(character="someone-new", personality=HONEST)
    assert sim.foods.own_menu("someone-new") == ()
    assert sim.feed("apple", clk()) is True and len(sim.hearts) == 5
    assert stage.said[-1] in ("喜欢就是喜欢", "这口我认，好吃"), "只有大家共用的那两句"
    picky, clk, stage = make(character="someone-new", personality=PICKY)
    assert picky.feed("apple", clk()) is True and picky.overlay == "shake" and picky.hearts == []
    assert stage.said[-1] in ("嘴挑的时候，见谅", "这口先不碰")


def test_the_festival_dinner_does_not_care_about_its_mood():
    sim, clk, stage = make(_at(2, 5), personality=PICKY)
    assert sim.feed("fish", clk()) is True
    assert stage.said == ["年年有余，真香"] and len(sim.hearts) == 4 and sim.overlay == "eat"
    assert sim.feed("freeze_dried", clk()) is True and sim.overlay == "shake", "平时的照旧看脾气"


# ---------------------------------------------------------------- 一天最多几口
def test_six_bites_a_day_and_then_it_shakes_its_head():
    sim, clk, stage = make()
    for _ in range(sim.FEED_MAX_A_DAY):
        assert sim.feed("dried_fish", clk()) is True
    assert bites(sim) == sim.FEED_MAX_A_DAY == 6
    assert sim.can_feed() is False
    full = sim.bond.points
    assert sim.feed("dried_fish", clk()) is True, "摇头也是一种回应"
    assert sim.overlay == "shake" and stage.said[-1] in lines_for(sim, "full")
    assert sim.bond.points == full and bites(sim) == 6, "吃不下了的那口不算"
    clk.advance(A_DAY)
    assert sim.can_feed(), "第二天又吃得下了"


def test_the_count_starts_over_when_the_app_restarts():
    sim, clk, stage = make()
    for _ in range(sim.FEED_MAX_A_DAY):
        sim.feed("dried_fish", clk())
    again, clk, stage = make()
    assert again.can_feed() and bites(again) == 0


def test_a_bite_you_did_not_like_still_counts():
    sim, clk, stage = make()
    sim.feed("lemon", clk())  # 咬了一口发现不爱吃
    assert bites(sim) == 1
    sim._fed_count = sim.FEED_MAX_A_DAY - 1
    sim.feed("lemon", clk())
    assert sim.can_feed() is False


# ---------------------------------------------------------------- 什么时候不接
@pytest.mark.parametrize(
    "busy",
    ["sleeping", "napping", "held", "dancing", "focus", "pomodoro", "exiting", "riddle", "scene"],
)
def test_it_does_not_eat_when_it_is_busy(busy):
    sim, clk, stage = make()
    if busy == "sleeping":
        sim.set_state("sleep", kind="manual", announce=False)
    elif busy == "napping":
        sim.set_state("sleep", kind="nap", announce=False)
    elif busy == "held":
        sim.pick_up()
    elif busy == "dancing":
        sim.set_state("dance")
    elif busy == "focus":
        sim.set_focus_manual(True)
    elif busy == "pomodoro":
        sim.start_pomodoro()
    elif busy == "exiting":
        sim.begin_exit(BOUNDS, now=clk())
    elif busy == "riddle":
        sim._riddle = object()
    elif busy == "scene":
        sim._in_scene = True
    said = len(stage.said)  # 开始番茄钟那一句是它自己说的，不算
    assert sim.can_feed() is False, busy
    assert sim.feed("dried_fish", clk()) is False, busy
    assert len(stage.said) == said and bites(sim) == 0 and fed_today(sim) == 0


def test_feeding_is_counted_in_the_companion_statistics():
    sim, clk, stage = make()
    sim.feed("dried_fish", clk())
    sim.feed("lemon", clk())
    assert (
        sim.stats.to_dict()["days"][time.strftime("%Y-%m-%d", time.localtime(clk()))]["feeds"] == 2
    )
    stat = DayStat.from_dict({"seconds": 10, "feeds": 3})
    assert stat.feeds == 3 and stat.to_dict()["feeds"] == 3
    assert "feeds" not in DayStat().to_dict()
    assert DayStat.from_dict({"feeds": -4}).feeds == 0 and DayStat.from_dict("x").feeds == 0


# ---------------------------------------------------------------- 过年那几样照旧
def test_the_reunion_dinner_is_still_decided_by_the_festival_table():
    sim, clk, stage = make(_at(2, 5))
    assert sim.feed("fish", clk()) is True
    assert stage.said == ["年年有余，真香"] and len(sim.hearts) == 4 and sim.overlay == "eat"
    assert sim.feed("dried_fish", clk()) is True, "年夜饭之外，平时的也照样吃"
    assert bites(sim) == 2


def test_feeding_while_it_walks_stops_it_for_a_moment():
    sim, clk, stage = make()
    sim.set_state("walk")
    assert sim.feed("dried_fish", clk()) is True
    assert sim.state == "idle" and sim.overlay == "eat"


def test_in_quiet_hours_it_eats_without_a_word():
    sim, clk, stage = make(_at(3, 3, 1))  # 凌晨一点，免打扰时段
    sim.policy.config.quiet_start = "23:00"
    sim.policy.config.quiet_end = "07:00"
    assert sim.policy.is_quiet_hours(clk())
    assert sim.feed("dried_fish", clk()) is True, "你喂它，它照吃"
    assert len(sim.hearts) == 5 and sim.overlay == "eat"
    assert stage.said == [], "免打扰时段：吃不说话"

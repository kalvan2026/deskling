"""性格：三根轴上的缓慢偏移；以及它落到桌宠身上是什么样（随口说的话偶尔带上脾气、
安静的它会把想说的话咽回去、每天结算一次、深夜的陪伴单独记）。"""

import random
import time

import pytest

from deskling.behavior.personality import (
    AXES,
    CLEAR_AT,
    MAX_OFFSET,
    START_OFFSET,
    Personality,
    daily_targets,
    describe,
)
from deskling.behavior.respond import KIND_REACT, KIND_USER
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.stats import CompanionStats, DayStat, day_key
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus


def _at(day, hour=10):
    return time.mktime((2026, 12, day, hour, 0, 0, 0, 0, -1))


def _day(seconds=8 * 3600.0, pats=0, chats=0, day=6):
    """「day 这一天」的陪伴记录。"""
    st = CompanionStats()
    d = st._today(_at(day))
    d.seconds, d.pats, d.chats = seconds, pats, chats
    return st


def _settle(p, day, **how):
    """在 day 这一天做一次结算：它看的是 day 的前一天你们怎么相处。"""
    return p.settle(_day(day=day - 1, **how), _at(day))


def _settle_days(p, days=(7, 8, 9, 10), **how):
    """过三天都这样的日子（第一天只是记下日子）。"""
    for day in days:
        _settle(p, day, **how)


def test_starts_neutral_and_says_nothing():
    p = Personality()
    assert p.traits() == ()
    assert p.prompt("zh") == "" and p.prompt("en") == ""
    assert p.hold_back() == 0.0 and p.boost() == 1.0
    assert p.to_dict() == {}


def test_targets_follow_how_you_spent_the_day():
    # 只聊不摸：黏人、安静、直率
    t = daily_targets(8 * 3600, pats=0, chats=40)
    assert t == {"clingy": 1.0, "lively": -1.0, "tsundere": -1.0}
    # 只摸不聊：独立、活泼、傲娇
    t = daily_targets(8 * 3600, pats=40, chats=0)
    assert t == {"clingy": -1.0, "lively": 1.0, "tsundere": 1.0}
    # 陪着但各忙各的：独立、安静；嘴上看不出什么
    t = daily_targets(8 * 3600, pats=1, chats=1)
    assert t == {"clingy": -1.0, "lively": -1.0, "tsundere": 0.0}
    # 又摸又聊：黏人、活泼；不偏不倚
    t = daily_targets(8 * 3600, pats=30, chats=30)
    assert t == {"clingy": 1.0, "lively": 1.0, "tsundere": 0.0}
    # 聊得比摸得多：直率
    assert daily_targets(8 * 3600, pats=10, chats=30)["tsundere"] == -1.0
    # 没陪：不动
    assert daily_targets(0, 5, 5) == dict.fromkeys(AXES, 0.0)


def test_first_day_only_remembers_the_date():
    p = Personality()
    assert p.settle(_day(chats=40), _at(7)) is False
    assert p.day == "2026-12-07"
    assert p.changed is False
    # 同一天再看也不结算
    assert p.settle(_day(chats=40), _at(7, 22)) is False


def test_talking_a_lot_makes_it_clingy_in_about_three_days():
    p = Personality()
    _settle(p, 7)
    # 第一天：只动了七分之一
    _settle(p, 8, chats=40)
    assert round(p.value("clingy"), 5) == round(MAX_OFFSET / 7, 5)
    assert p.trait("clingy") == ""  # 还看不出来
    _settle(p, 9, chats=40)
    assert p.trait("clingy") == ""  # 第二天还是看不出来
    _settle(p, 10, chats=40)
    assert p.value("clingy") > CLEAR_AT
    assert p.traits() == ("clingy", "quiet", "direct")
    assert p.prompt("zh").startswith("它最近有点黏你")
    assert p.prompt("en").startswith("Lately it is a bit clingy")
    assert p.hold_back() == 0.4  # 安静的它会咽回去一些话
    assert p.boost() == 1.0


def test_petting_a_lot_makes_it_lively():
    p = Personality()
    _settle_days(p, pats=60)
    assert p.traits() == ("independent", "lively", "tsundere")
    assert p.boost() == 1.5
    assert p.hold_back() == 0.0


def test_days_you_were_away_do_not_count():
    p = Personality()
    _settle_days(p, chats=40)
    before = dict(p.offset)
    # 离开一周，回来的那天只待了一小会儿：什么都没变
    for day in range(10, 18):
        _settle(p, day, seconds=300, chats=40)
    assert p.offset == before
    # 完全没记录的日子也一样
    assert p.settle(CompanionStats(), _at(18)) is False
    assert p.offset == before
    # 根本没有统计（没装那个模块）也不报错
    assert p.settle(None, _at(19)) is False


def test_neutral_days_pull_it_back():
    p = Personality()
    _settle_days(p, chats=40)
    assert p.trait("clingy") == "clingy"
    for day in range(10, 40):
        _settle(p, day, pats=40, chats=40)
    assert p.traits() == ("clingy", "lively")  # 又摸又聊的人：嘴上的直率收回去了
    for day in range(40, 80):
        _settle(p, day, pats=1, chats=1)
    assert p.trait("clingy") == "independent"


def test_offset_never_leaves_the_band():
    p = Personality()
    for day in range(7, 400):
        p.settle(_day(day=day - 1, pats=500, chats=500), _at(7) + (day - 7) * 86400)
        for axis in AXES:
            assert -MAX_OFFSET <= p.value(axis) <= MAX_OFFSET


def test_clock_going_backwards_only_moves_the_date():
    p = Personality()
    _settle_days(p, chats=40)
    before = dict(p.offset)
    assert _settle(p, 7) is False
    assert p.offset == before and p.day == "2026-12-07"


def test_reset_clears_everything():
    p = Personality()
    _settle_days(p, pats=60)
    assert p.reset() is True
    assert p.changed is False and p.to_dict() == {"day": "2026-12-10"}
    assert p.reset() is False


def test_only_the_so_so_bites_follow_its_mood():
    """最爱吃和绝不吃的是它本来的口味；写「还行」的那几样，看它最近傲不傲娇。"""
    plain = Personality()
    assert [plain.taste(t) for t in ("love", "ok", "no")] == [("love", ""), ("ok", ""), ("no", "")]
    picky = Personality({"tsundere": CLEAR_AT})  # 刚刚看得出傲娇
    assert picky.taste("ok") == ("no", "tsundere"), "傲娇的它嘴挑：还行的咬一口就摇头"
    honest = Personality({"tsundere": -CLEAR_AT})
    assert honest.taste("ok") == ("love", "direct"), "有话直说的它不装：还行的也吃得香"
    for p in (picky, honest):
        assert p.taste("love") == ("love", "") and p.taste("no") == ("no", ""), "本来的口味不变"
    for other in ({"clingy": 0.25}, {"lively": -0.25}, {"clingy": -0.25, "lively": 0.25}):
        assert Personality(other).taste("ok") == ("ok", ""), "别的脾气不管嘴"
    # 食物表上写坏的：当「还行」算，也不跟着脾气变
    assert honest.taste("yummy") == ("ok", "") and picky.taste(None) == ("ok", "")


def test_how_you_treat_it_decides_how_picky_it_is():
    p = Personality()
    assert p.taste("ok") == ("ok", "")
    _settle_days(p, pats=60)  # 只摸不聊的人：嘴上不老实
    assert p.taste("ok") == ("no", "tsundere")
    for day in range(10, 40):  # 后来又摸又聊：嘴上的直率收回去了
        _settle(p, day, pats=40, chats=40)
    assert p.taste("ok") == ("ok", ""), "脾气回到中间，口味也回来"
    for day in range(40, 44):  # 只聊不摸的人：有话直说
        _settle(p, day, pats=1, chats=40)
    assert p.taste("ok") == ("love", "direct")
    assert p.reset() is True and p.taste("ok") == ("ok", ""), "调回默认：立即恢复"


def test_round_trip_and_bad_data():
    p = Personality()
    _settle_days(p, chats=40)
    data = p.to_dict()
    assert set(data) == {"clingy", "lively", "tsundere", "day"}
    again = Personality.from_dict(data)
    assert again.day == p.day
    for axis in AXES:  # 存盘时只留四位小数
        assert again.value(axis) == round(p.value(axis), 4)
    # 结算到哪一天也要跟着存：不然重启以后每次都被当成第一天
    assert Personality.from_dict(Personality().to_dict()).day == ""
    # 坏数据：越界的夹回来，不是数的回到 0，类型不对的当空
    weird = Personality.from_dict({"clingy": 99, "lively": "x", "tsundere": None, "day": 5})
    assert weird.value("clingy") == MAX_OFFSET
    assert weird.value("lively") == 0.0 and weird.value("tsundere") == 0.0
    assert weird.day == "5"
    assert Personality.from_dict("nope").day == ""
    assert Personality.from_dict([1, 2]).traits() == ()


def test_axis_names_for_settings():
    assert describe("clingy", True) == "黏人"
    assert describe("clingy", False, "en") == "Independent"
    assert describe("tsundere", True, "en") == "Tsundere"
    assert describe("lively", False) == "安静"


# ---------------------------------------------------------------- 领养时挑的那一口
def test_the_tint_you_pick_at_adoption_is_small_and_shows_at_once():
    p = Personality()
    assert p.tint({"clingy": 1, "tsundere": -1}) is True
    assert START_OFFSET == MAX_OFFSET / 2, "幅度小：满偏移的一半"
    assert CLEAR_AT < START_OFFSET < MAX_OFFSET, "过了看得出来的线，离满还远"
    assert p.value("clingy") == START_OFFSET and p.value("tsundere") == -START_OFFSET
    assert p.value("lively") == 0.0, "没挑的那根不动"
    assert p.traits() == ("clingy", "direct") and p.changed
    assert p.tint({"clingy": 1, "tsundere": -1}) is False, "再挑一回一样的：不算动过"
    assert p.tint({}) is False and p.tint(None) is False
    assert Personality().tint({"no_such_axis": 1}) is False


def test_a_tint_that_makes_no_sense_changes_nothing():
    p = Personality()
    assert p.tint({"clingy": None, "lively": "x", "tsundere": [1]}) is False
    assert p.traits() == () and p.to_dict() == {}
    assert p.tint("clingy") is False
    leaning = Personality()
    assert leaning.tint({"clingy": 0.5}) is True and leaning.value("clingy") == START_OFFSET
    other = Personality()
    other.tint({"clingy": -3})
    assert other.value("clingy") == -START_OFFSET, "认得出正负就行"
    still = Personality()
    still.tint({"clingy": 0})
    assert still.value("clingy") == 0.0 and still.to_dict() == {}


def test_the_tint_is_saved_before_the_first_settlement():
    """挑完就存：不然重启一回，那一口性子就没了。"""
    p = Personality()
    p.tint({"lively": 1})
    assert p.to_dict() == {"lively": START_OFFSET}
    assert Personality.from_dict(p.to_dict()).value("lively") == START_OFFSET
    assert p.reset() is True and p.to_dict() == {}, "调回默认：那一口也清掉"


def test_the_tint_still_settles_with_how_you_treat_it():
    p = Personality()
    p.tint({"clingy": 1})
    _settle(p, 7)  # 第一次见面：只记下日子
    assert p.value("clingy") == START_OFFSET
    _settle(p, 8, chats=40)  # 顺着来：和没挑过的一样，照常慢慢涨
    assert p.value("clingy") == pytest.approx(START_OFFSET + (MAX_OFFSET - START_OFFSET) / 7)

    against = Personality()
    against.tint({"clingy": 1})
    _settle(against, 7)
    for day in range(8, 14):  # 只摸不聊的人：一天就看不出黏人，第六天翻到另一头
        _settle(against, day, pats=40)
        if day == 8:
            assert against.trait("clingy") == "", "反着来一天就看不出"
        if day == 12:
            assert against.trait("clingy") == "", "还没翻过去"
    assert against.trait("clingy") == "independent"
    assert -MAX_OFFSET < against.value("clingy") < -CLEAR_AT


def test_left_alone_the_tint_fades_in_about_three_days():
    """挑的那一口只是个开头：相处在正中间的日子，三天左右就淡回看不出来。"""
    even = {  # 让这一根轴的目标是 0 的相处：(陪了多久, 摸了几下, 聊了几句)
        "clingy": (72000, 35, 18),
        "lively": (14400, 7, 4),
        "tsundere": (14400, 5, 5),
    }
    for axis, (seconds, pats, chats) in even.items():
        assert daily_targets(seconds, pats, chats)[axis] == pytest.approx(0.0), axis
        p = Personality()
        p.tint({axis: 1})
        _settle(p, 7)
        for day in (8, 9):
            _settle(p, day, seconds=seconds, pats=pats, chats=chats)
            assert p.trait(axis), (axis, day)
        _settle(p, 10, seconds=seconds, pats=pats, chats=chats)
        assert p.trait(axis) == "", (axis, "第三天淡回线内")
        assert 0.0 < p.value(axis) < CLEAR_AT, "还在那儿，只是看不出来"


# ---------------------------------------------------------------- 落到桌宠身上
BOUNDS = Bounds(0, 1919, 1079)


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _run(sim, clk, idle: float = 5.0) -> None:
    """主循环照常跑三秒。"""
    for _ in range(43):
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, idle)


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


def _pet(hour: int = 15, day: int = 3, **state):
    """一只闲着的猫猫（2027 年 3 月 ``day`` 日 ``hour`` 点）。``state`` 原样传给 PetSim。"""
    clk = Clock(time.mktime((2027, 3, day, hour, 0, 0, 0, 0, -1)))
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
    return sim, clk, stage


def _speak(sim, times: int) -> list:
    out = []
    for _ in range(times):
        sim.speak_random(KIND_REACT)
        out.append(sim._last_spoken)
    return out


def _cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def test_a_pet_without_a_leaning_never_swaps_a_line_and_never_draws():
    sim, clk, stage = _pet()
    sim._vrng = Counting(5)
    sim.TRAIT_LINE_CHANCE = 1.0  # 概率拉满，也换不出别的
    assert sim._trait_pool() == ()
    said = _speak(sim, 40)
    assert said and set(said) <= set(sim.lines)
    assert sim._vrng.calls == 0, "没有偏向：连随机数都不抽，别处的随机不受影响"


def test_a_pet_with_a_leaning_sometimes_speaks_like_itself():
    sim, clk, stage = _pet(personality={"lively": 0.25})
    sim.lines[:] = ["随便看看"]  # 闲逛只有这一句：换没换一眼就看得出
    pool = sim._trait_pool()
    assert "今天脚步都轻了" in pool and "来，转个圈" in pool, "角色自己的 + 大家共用的"
    sim.TRAIT_LINE_CHANCE = 0.0
    assert _speak(sim, 10) == ["随便看看"] * 10
    sim.TRAIT_LINE_CHANCE = 1.0
    said = _speak(sim, 12)
    assert set(said) <= set(pool), "换出来的都是这个脾气才会说的"
    assert all(a != b for a, b in zip(said, said[1:])), "不连着说同一句"


def test_the_tint_shows_in_what_it_does_from_the_first_day():
    """领养时挑的那一口，当天就看得见：安静的它会咽话，傲娇的它嘴挑。"""
    sim, clk, stage = _pet(personality={"tsundere": START_OFFSET, "lively": -START_OFFSET})
    assert sim.personality.traits() == ("quiet", "tsundere")
    assert sim.personality.hold_back() == 0.4
    assert sim.personality.taste("ok") == ("no", "tsundere")
    assert sim._trait_pool(), "这个脾气才会说的那几句，它一开口就可能说"
    assert sim.personality.to_dict() == {"tsundere": START_OFFSET, "lively": -START_OFFSET}


def test_left_to_the_default_chance_about_three_in_ten_come_from_the_leaning():
    sim, clk, stage = _pet(personality={"tsundere": -0.25})
    sim.lines[:] = ["随便看看"]
    sim._vrng = random.Random(2027)
    pool = set(sim._trait_pool())
    assert {"有话我就直说", "你回来我挺高兴"} <= pool, "直率的它有话直说"
    said = _speak(sim, 400)
    swapped = [line for line in said if line in pool]
    assert set(said) - pool == {"随便看看"}
    assert 0.22 <= len(swapped) / len(said) <= 0.38, "默认三成：偶尔，不是句句"


def test_leanings_are_merged_and_an_english_pet_speaks_english():
    sim, clk, stage = _pet(personality={"clingy": 0.25, "lively": -0.25})
    pool = sim._trait_pool()
    assert sim.personality.traits() == ("clingy", "quiet")
    assert len(pool) == len(set(pool)), "两个脾气的句子合在一起，重复的只算一次"
    assert {"你再摸一下嘛", "安静待着也挺好"} <= set(pool)
    sim.set_language("en", force=True)
    pool = sim._trait_pool()
    assert "One more pat, please" in pool and "Just sitting here is nice" in pool
    assert not any(_cjk(line) for line in pool), "英文界面上不能漏一句中文"


def _held_back(seeds, **state) -> list:
    """它自己想说一句话：这些运气下，说出口了没有。"""
    out = []
    for seed in seeds:
        sim, clk, stage = _pet(**state)
        sim._vrng = random.Random(seed)
        stage.said.clear()
        sim._say_auto(["随便看看", "发会儿呆", "看屏幕"], "随便看看", clk())
        out.append(bool(stage.said))
    return out


def test_a_quiet_pet_holds_back_some_of_its_own_words():
    plain, clk, stage = _pet()
    plain._vrng = Counting(1)
    assert [plain._holds_back() for _ in range(50)] == [False] * 50
    assert plain._vrng.calls == 0, "脾气不明显：连随机数都不抽"

    quiet, clk, stage = _pet(personality={"lively": -0.25})
    quiet._vrng = random.Random(9)
    held = [quiet._holds_back() for _ in range(400)]
    assert 0.3 <= sum(held) / len(held) <= 0.5, "四成左右咽回去"
    seeds = range(40)
    assert all(_held_back(seeds)), "平时它想说就说"
    spoken = _held_back(seeds, personality={"lively": -0.25})
    assert 6 <= spoken.count(False) <= 26, "安静的它：有的话没说出口"
    assert spoken.count(True), "也不是一句都不说"


def test_when_you_talk_to_a_quiet_pet_it_still_answers():
    sim, clk, stage = _pet(personality={"lively": -0.25})
    sim._vrng = random.Random(1)
    for _ in range(20):
        sim.speak_random(KIND_USER)  # 你点了「说句话」
        assert stage.said, "你找它说话，它不咽回去"


def test_the_leaning_settles_once_a_day_as_the_main_loop_runs():
    # 九号那天聊了一整天（已经结算到九号）；十号主循环跑起来，它按那一天的相处结算
    sim, clk, stage = _pet(day=10, personality={"day": "2027-03-09"})
    sim.stats.days["2027-03-09"] = DayStat(seconds=8 * 3600.0, chats=40)
    sim.PERSONALITY_TICK_SEC = 0.0
    assert sim.personality.traits() == ()
    sim.progress_dirty = False
    _run(sim, clk)
    assert sim.personality.day == "2027-03-10" and sim.personality.value("clingy") > 0
    assert sim.progress_dirty, "性格变了要存盘"
    value = sim.personality.value("clingy")
    sim.progress_dirty = False
    _run(sim, clk)
    assert sim.personality.value("clingy") == value, "同一天只结算一次"


def test_late_night_company_is_counted_as_such():
    night, clk, stage = _pet(hour=23)
    _run(night, clk)
    today = night.stats.days[day_key(clk())]
    assert 0 < today.night <= today.seconds, "深夜陪着你的那一段单独记一笔"

    day, clk, stage = _pet(hour=15)
    _run(day, clk)
    assert day.stats.days[day_key(clk())].night == 0, "白天的陪伴不算熬夜"

    away, clk, stage = _pet(hour=23)
    _run(away, clk, idle=900.0)
    assert away.stats.days == {}, "你不在电脑前，不算陪着你"

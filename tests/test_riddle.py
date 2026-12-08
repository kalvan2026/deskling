"""元宵灯谜落到行为层是什么样：它转过身朝屏幕左边侧着耳朵，说出谜面，等你点；
猜对给一盏小灯笼，猜错把答案告诉你，到点没猜就作罢。一天里每条只问一次，
你忙你的、它忙它的，都不问。灯谜数据本身在 test_festivals.py。"""

from __future__ import annotations

import random
import time

import pytest

from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.story import load_stories
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus

BOUNDS = Bounds(0, 1919, 1079)
NO_NAPS = {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}  # 不打盹、不自己睡
STORIES = tuple(load_stories(lang="zh"))
ASKED = "2027-02-20:lantern_festival:"  # 存档里记「这条问过了」的前缀


def _at(year, month, day, hour=15) -> float:
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


LANTERN = _at(2027, 2, 20)
DAY = 86400.0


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
        self.calls = 0

    def say(self, text: str) -> None:
        self.said.append(text)

    def call(self) -> None:
        self.calls += 1

    def npc_enter(self, npc: str) -> int:
        return 40

    def npc_say(self, npc: str, text: str) -> None:
        pass

    def npc_exit(self, npc: str) -> None:
        pass


def make(now: float = LANTERN, **kwargs):
    kwargs.setdefault("festivals", FestivalEngine(enabled=True))
    clk = Clock(now)
    stage = Stage()
    bus = EventBus()
    events: dict = {}
    for name in ("pet.choices", "pet.item_found", "pet.riddle_ended"):
        events[name] = []
        bus.subscribe(name, lambda event, name=name: events[name].append(dict(event.data)))
    sim = PetSim(
        sink=stage,
        bus=bus,
        rng=random.Random(11),
        clock=clk,
        config=config_from_dict(NO_NAPS, env={}),
        **kwargs,
    )
    sim.set_state("idle", duration=600.0)
    return sim, clk, stage, events


def run(sim, clk, seconds: float, idle: float = 5.0) -> None:
    """主循环照常跑 ``seconds`` 秒。"""
    for _ in range(int(round(seconds / 0.07))):
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, idle)


def first_riddle(sim) -> str:
    return sim.festivals.riddles(sim._now)[0][2].question()


# ---------------------------------------------------------------- 出谜
def test_it_turns_to_the_left_and_asks():
    sim, clk, stage, events = make()
    sim.dir, sim.flip = 1, False
    assert sim.start_riddle(clk())
    assert sim.in_riddle and sim.choice_pending
    assert stage.said == ["白天睡夜里醒，程序员老朋友"], "谜面就是它说的一句话"
    assert (sim.dir, sim.flip) == (-1, True) and sim.overlay == "listen", "朝着屏幕那边听"
    assert sim.state == "idle"
    assert events["pet.choices"] == [
        {
            "beat": "riddle",
            "options": [("0", "咖啡"), ("1", "熬夜"), ("2", "鼠标")],
            "timeout": sim.CHOICE_WAIT_SEC,
        }
    ], "三个选项交给气泡"
    assert sim.festivals.to_dict()["riddle_asked"] == [ASKED + "0"], "问过了要记下来"
    assert sim.progress_dirty, "存盘：重启不再问同一条"
    run(sim, clk, 3.0)
    assert sim.in_riddle and stage.said == ["白天睡夜里醒，程序员老朋友"], "等着，不催"


def test_getting_it_right_earns_a_little_lantern():
    sim, clk, stage, events = make()
    sim.start_riddle(clk())
    assert sim.choose("1", clk()) is True
    assert len(sim.hearts) == 5 and stage.calls == 1, "开心得叫了一声"
    assert stage.said[-1] == "小灯笼拿好，你猜对了"
    assert events["pet.item_found"] == [{"item": "lantern_charm", "emoji": "🏮", "label": "小灯笼"}]
    assert sim.festivals.reward_pocket("zh") == [("🏮", "小灯笼")], "赢来的进得口袋"
    assert sim.in_riddle, "这句话还没说完，先别走开"
    ended = len(events["pet.riddle_ended"])
    run(sim, clk, 4.5)
    assert not sim.in_riddle and sim.overlay != "listen"
    assert events["pet.riddle_ended"][ended:] == [
        {"festival": "lantern_festival", "answered": True}
    ]
    assert sim.choose("1", clk()) is False, "已经收起来了"


def test_getting_it_wrong_only_tells_you_the_answer():
    sim, clk, stage, events = make()
    sim.start_riddle(clk())
    points = sim.bond.points
    assert sim.choose("0", clk()) is True
    assert stage.said[-1] in ("其实是熬夜呀", "原来是熬夜呀")
    assert sim.hearts == [] and events["pet.item_found"] == [], "不扣、不骂，也没有奖励"
    assert sim.bond.points == points and sim.festivals.rewards == []
    assert sim.choose("1", clk()) is False, "答过了就不能改口"
    run(sim, clk, sim.CHOICE_WAIT_SEC)
    assert not sim.in_riddle
    assert sim.start_riddle(clk()), "猜错了也接着问下一条"
    assert first_riddle(sim) != "白天睡夜里醒，程序员老朋友"


def test_a_click_that_is_not_an_answer_changes_nothing():
    sim, clk, stage, events = make()
    sim.start_riddle(clk())
    for odd in ("9", "-1", "x", "1.5", "", None):
        assert sim.choose(odd, clk()) is False, odd
    assert sim.in_riddle and not sim._riddle.answered and stage.calls == 0
    assert sim.skip_choice(clk()) is True, "把气泡收起来：这条就算问过了"
    assert not sim.in_riddle and stage.said == ["白天睡夜里醒，程序员老朋友"]


def test_left_unanswered_it_gives_up_quietly_when_the_time_is_up():
    sim, clk, stage, events = make()
    sim.start_riddle(clk())
    run(sim, clk, sim.CHOICE_WAIT_SEC + 1.0)
    assert not sim.in_riddle and not sim.choice_pending and sim.overlay is None
    assert stage.said == ["白天睡夜里醒，程序员老朋友"], "到点了也不催"
    assert events["pet.riddle_ended"] == [{"festival": "lantern_festival", "answered": False}]
    assert [index for _, index, _ in sim.festivals.riddles(clk())] == list(range(1, 12)), (
        "没猜的那条今天不再问"
    )


def test_each_riddle_is_asked_once_a_day_and_again_next_year():
    sim, clk, stage, events = make()
    total = len(sim.festivals.find("lantern_festival").riddles)
    asked = []
    for _ in range(total + 2):
        if sim.start_riddle(clk()):
            asked.append(stage.said[-1])
            sim.interrupt(clk())  # 每条都不猜，直接收起来
    assert len(asked) == total == len(set(asked)) and total >= 10
    assert sim.start_riddle(clk()) is False, "今天的都问过了"
    assert sim.can_feed(), "不影响吃汤圆"
    sim, clk, stage, events = make(_at(2028, 2, 20, 19))
    assert sim.start_riddle(clk()) and stage.said[-1] == asked[0], "明年元宵重新问"


def test_an_interrupted_riddle_is_not_asked_again_today():
    sim, clk, stage, events = make()
    sim.start_riddle(clk())
    assert sim.interrupt(clk()) is True, "你点了菜单：谜面收起来"
    assert not sim.in_riddle and sim.overlay is None
    assert events["pet.riddle_ended"][-1]["answered"] is False
    assert sim.interrupt(clk()) is False, "已经收起来了"
    assert sim.start_riddle(clk()) and stage.said[-1] != "白天睡夜里醒，程序员老朋友", (
        "这条算问过了：它不会追着你再问一遍"
    )
    sim.start_riddle(clk())
    sim.pick_up()  # 被拎起来：也收起来
    assert not sim.in_riddle


# ---------------------------------------------------------------- 什么时候不问
@pytest.mark.parametrize(
    "busy",
    [
        "not_lantern_festival",
        "festivals_off",
        "no_festival_table",
        "held",
        "sleeping",
        "exiting",
        "in_a_scene",
        "quiet_hours",
        "focus",
        "already_asking",
    ],
)
def test_it_does_not_ask_when_the_moment_is_wrong(busy):
    now = LANTERN
    kwargs = {}
    if busy == "not_lantern_festival":
        now = LANTERN + DAY
    elif busy == "festivals_off":
        kwargs["festivals"] = FestivalEngine(enabled=False)
    elif busy == "no_festival_table":
        kwargs["festivals"] = None
    sim, clk, stage, events = make(now, **kwargs)
    if busy == "held":
        sim.pick_up()
    elif busy == "sleeping":
        sim.set_state("sleep", kind="manual", announce=False)
    elif busy == "exiting":
        sim.begin_exit(BOUNDS, now=clk())
    elif busy == "in_a_scene":
        sim._in_scene = True
    elif busy == "quiet_hours":
        sim.policy.config.quiet_start = "00:00"
        sim.policy.config.quiet_end = "23:59"
    elif busy == "focus":
        sim.set_focus_manual(True, clk())
    elif busy == "already_asking":
        assert sim.start_riddle(clk())
    stage.said.clear()
    offered = len(events["pet.choices"])
    assert sim.start_riddle(clk()) is False, busy
    assert stage.said == [] and len(events["pet.choices"]) == offered, busy
    assert sim.in_riddle is (busy == "already_asking"), busy
    if busy == "already_asking":
        assert sim.festivals.to_dict()["riddle_asked"] == [ASKED + "0"], "没有多问一条"


def test_while_it_waits_for_your_answer_a_pat_is_only_a_pat():
    sim, clk, stage, events = make()
    sim.start_riddle(clk())
    assert sim.overlay == "listen"
    sim.pet(100, 40)
    assert 3 <= len(sim.hearts) <= 5 and stage.said == ["白天睡夜里醒，程序员老朋友"], (
        "摸它：冒爱心，不换话"
    )
    assert sim.in_riddle and sim.overlay == "listen", "还在等你的答案"
    assert sim.feed("tangyuan", clk()) is False and sim.can_feed() is False, "先猜谜，再吃汤圆"
    assert sim.story_due("rest", clk()) is None, "剧情也不插队"


def test_in_english_it_asks_and_answers_in_english():
    sim, clk, stage, events = make()
    sim.set_language("en", force=True)
    sim.start_riddle(clk())
    assert stage.said == ["Asleep by day, awake at night"]
    assert [label for _, label in events["pet.choices"][0]["options"]] == [
        "Coffee",
        "Staying up late",
        "A mouse",
    ]
    sim.choose("2", clk())
    assert stage.said[-1] in ("It's Staying up late, actually", "It was Staying up late")
    run(sim, clk, sim.CHOICE_WAIT_SEC)
    assert sim.start_riddle(clk())
    sim.choose("1", clk())
    assert stage.said[-1] == "This lantern is yours. You got it"
    assert events["pet.item_found"][-1]["label"] == "Little lantern"


def test_what_was_asked_and_won_survives_a_restart():
    sim, clk, stage, events = make()
    sim.start_riddle(clk())
    sim.choose("1", clk())  # 猜对了第一条
    run(sim, clk, sim.CHOICE_WAIT_SEC)
    assert sim.start_riddle(clk())
    sim.interrupt(clk())  # 第二条没猜，直接收起来
    restored = FestivalEngine(enabled=True)
    restored.load_dict(sim.festivals.to_dict())

    again, clk, stage, events = make(festivals=restored)
    assert again.festivals.reward_pocket("zh") == [("🏮", "小灯笼")], "赢来的还在口袋里"
    assert [index for _, index, _ in again.festivals.riddles(clk())] == list(range(2, 12))
    assert again.start_riddle(clk()) and stage.said[-1] != "它一跑，全公司都紧张", "问过的不再问"
    again.choose(str(again._riddle.riddle.answer), clk())
    assert events["pet.item_found"] == [], "小灯笼只有一盏"
    assert stage.said[-1] in ("猜对啦，小脑袋瓜真灵", "答对啦，真机灵"), "没有东西可给，也照样夸你"

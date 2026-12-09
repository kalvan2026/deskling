"""节日里的互动落到行为层是什么样：迎财神蹦两下、跨年那一句只说一次、年夜饭投喂、
年货和红包、来回改系统时间不卡在剧情里也不重复发东西、关节日模式后什么都不剩。

节日表本身（档期、解析、存档）在 test_festivals.py；这里看的是 sim 拿着内置的节日表
和内置的剧情跑起来的样子。日期用的是内置表里的档期（除夕 2 月 5 日、初一 2 月 6 日、
初五 2 月 10 日，年味 1 月 26 日到 2 月 20 日）。"""

from __future__ import annotations

import random
import time

from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.idle_actions import IDLE_ACTIONS, IdleActionScheduler
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.story import StoryPlayer, load_stories
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus

BOUNDS = Bounds(0, 1919, 1079)
NO_NAPS = {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}  # 不打盹、不自己睡
ALL_STORIES = tuple(load_stories(lang="zh"))
SPRING_ONLY = tuple(story for story in ALL_STORIES if story.id == "spring")


def _at(month, day, hour=14, minute=0, second=0, year=2027) -> float:
    return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


class Stage:
    """接住 sim 交出来的表演。"""

    def __init__(self) -> None:
        self.pet_lines: list = []
        self.snail_lines: list = []
        self.on_stage = False

    def say(self, text: str) -> None:
        self.pet_lines.append(text)

    def call(self) -> None:
        pass

    def npc_enter(self, npc: str) -> int:
        self.on_stage = True
        return 40

    def npc_say(self, npc: str, text: str) -> None:
        self.snail_lines.append(text)

    def npc_exit(self, npc: str) -> None:
        self.on_stage = False


def make(now: float, *, stories=ALL_STORIES, enabled: bool = True):
    clk = Clock(now)
    stage = Stage()
    bus = EventBus()
    sim = PetSim(
        sink=stage,
        bus=bus,
        rng=random.Random(11),
        clock=clk,
        config=config_from_dict(NO_NAPS, env={}),
        story=StoryPlayer(stories),
        festivals=FestivalEngine(enabled=enabled),
    )
    sim.adopted_at = "2020-01-01T09:00:00"  # 领养很久了：只看别的条件
    return sim, clk, stage, bus


def run(sim, clk, seconds: float, idle: float = 5.0) -> None:
    """主循环照常跑 ``seconds`` 秒。"""
    for _ in range(int(round(seconds / 0.07))):
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, idle)


def play(sim, clk, choose=None) -> None:
    """把正在放的这一段放完（停在选项上就按 ``choose`` 点一个）。"""
    picked = False
    for _ in range(6000):
        if not sim.in_scene:
            break
        if sim.choice_pending and choose is not None and not picked:
            assert sim.choose(choose, clk())
            picked = True
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, 5.0)
    assert not sim.in_scene, "这一段放了七分钟还没完"


# ---------------------------------------------------------------- 初五迎财神
def test_wealth_day_makes_it_hop_twice_and_only_once_that_day():
    sim, clk, stage, bus = make(_at(2, 10))
    landed = []
    bus.subscribe("pet.landed", lambda event: landed.append(event.at))
    assert stage.pet_lines == []  # 彩蛋不说话，只蹦

    assert sim.festival_reaction(clk()) is True
    run(sim, clk, 7.0)  # 第一下落地、歇一拍，再蹦第二下
    assert len(landed) == 2  # 蹦了两下
    assert sim.state not in ("fall", "held")
    assert sim.festival_reaction(clk()) is False  # 这一天不再来第二回

    assert sim.festival_reaction(_at(2, 11)) is False  # 过了初五就没有了
    assert sim.festival_reaction(_at(2, 10, year=2028)) is True  # 明年初五还会来


def test_the_once_a_day_things_mark_the_save_dirty():
    """「今天做过 / 说过了」得落盘：不然同一天重启，小动效和拜年话会再来一遍。"""
    sim, clk, stage, bus = make(_at(2, 10))
    sim.progress_dirty = False
    assert sim.festival_reaction(clk()) is True
    assert sim.progress_dirty is True

    sim, clk, stage, bus = make(_at(2, 10, 9, 0))  # 初五的拜年
    sim.progress_dirty = False
    assert sim.festival_lines(clk()) is True
    assert sim.progress_dirty is True


def test_a_busy_pet_saves_the_little_dance_for_later():
    sim, clk, stage, bus = make(_at(2, 10))

    sim.manual_sleep(clk())
    assert sim.festival_reaction(clk()) is False  # 睡着：先不做
    sim.command("wake", clk())

    assert sim.set_focus_manual(True, clk())  # 专注里看书：先不做
    assert sim.festival_reaction(clk()) is False
    sim.set_focus_manual(False, clk())

    beat = sim.story.find("ch2_blank")
    assert sim.start_scene(beat, clk())
    assert sim.festival_reaction(clk()) is False  # 放着剧情：先不做
    sim.interrupt(clk())

    assert sim.festival_reaction(clk()) is True  # 空下来了：这一下没丢


def test_days_without_a_little_dance_do_nothing():
    sim, clk, stage, bus = make(_at(2, 11))
    assert sim.festival_reaction(clk()) is False
    assert sim.command("jump", clk()) is None  # 别的日子想跳还是能跳（指令照常）


# ---------------------------------------------------------------- 跨年那一句和拜年
def test_midnight_wish_is_said_once_and_covers_that_mornings_greeting():
    sim, clk, stage, bus = make(_at(2, 5, 23, 59))
    assert sim.festival_lines(clk()) is False  # 还没到零点

    clk.now = _at(2, 6, 0, 0, 20)
    assert sim.festival_lines(clk()) is True
    assert stage.pet_lines == ["新年快乐"]
    # 刚说过「新年快乐」：不隔二十秒再拜一遍年，这一年也不会说第二遍
    assert sim.festival_lines(clk()) is False
    clk.now = _at(2, 5, 22, 0)  # 时针拨回除夕
    assert sim.festival_lines(clk()) is False
    clk.now = _at(2, 6, 3, 0)  # 再拨回来
    assert sim.festival_lines(clk()) is False
    assert stage.pet_lines == ["新年快乐"]
    clk.now = _at(2, 7, 9, 0)  # 初二的拜年照常
    assert sim.festival_lines(clk()) is True
    assert stage.pet_lines[-1] == "初二啦，多吃点好吃的"
    assert sim.festival_lines(clk()) is False  # 一天只说一次

    # 明年还会说
    clk.now = _at(2, 6, 0, 10, year=2028)
    assert sim.festival_lines(clk()) is True
    assert stage.pet_lines[-1] == "新年快乐"


def test_a_fresh_year_still_greets_you_if_you_missed_midnight():
    """半夜没开着桌宠（或者屏幕锁着）：初一早上打开，那一句拜年不会因为错过了零点就没了。"""
    sim, clk, stage, bus = make(_at(2, 6, 10, 0))
    assert sim.festival_lines(clk()) is True
    assert stage.pet_lines == ["大年初一，新年好呀"]


def test_festival_lines_wait_while_it_is_busy_and_are_not_wasted():
    sim, clk, stage, bus = make(_at(2, 6, 0, 0, 30))
    assert sim.set_focus_manual(True, clk())
    assert sim.festival_lines(clk()) is False  # 专注里不说，也不白白用掉
    sim.set_focus_manual(False, clk())
    sim.manual_sleep(clk())
    assert sim.festival_lines(clk()) is False  # 睡着也一样
    sim.command("wake", clk())
    assert sim.festival_lines(clk()) is True
    assert stage.pet_lines.count("新年快乐") == 1  # 前面两句是它睡下、被叫醒时说的


# ---------------------------------------------------------------- 年夜饭
def test_dinner_can_be_fed_only_during_the_reunion_days():
    sim, clk, stage, bus = make(_at(2, 5))
    assert sim.feed("fish", clk()) is True
    assert stage.pet_lines[-1] == "年年有余，真香"
    assert len(sim.hearts) >= 4
    assert sim.feed("tangyuan", clk()) and stage.pet_lines[-1] == "甜甜的，团团圆圆"
    assert sim.feed("dumpling", clk()) and stage.pet_lines[-1] == "热乎饺子，过年啦"
    assert sim.feed("pizza", clk()) is False  # 菜单上没有的
    before = list(stage.pet_lines)
    assert sim.feed("fish", _at(1, 20)) is False  # 不在饭点
    assert sim.feed("fish", _at(2, 8)) is False
    assert stage.pet_lines == before


def test_dinner_is_politely_declined_while_it_is_busy():
    sim, clk, stage, bus = make(_at(2, 5))
    assert sim.set_focus_manual(True, clk())
    assert sim.feed("fish", clk()) is False  # 专注里看书，不接这一口
    sim.set_focus_manual(False, clk())
    sim.manual_sleep(clk())
    assert sim.feed("fish", clk()) is False  # 睡着别喂
    sim.command("wake", clk())
    assert sim.start_scene(sim.story.find("ch2_blank"), clk())
    assert sim.feed("fish", clk()) is False  # 放着剧情也不接
    sim.interrupt(clk())
    assert sim.feed("fish", clk()) is True


# ---------------------------------------------------------------- 年货和红包
def test_a_pat_opens_one_packet_a_day_and_a_chat_stocks_one_good_a_day():
    sim, clk, stage, bus = make(_at(2, 5))
    goods = sim.festivals
    bond_before = sim.bond.points

    sim.pet(66, 98)
    run(sim, clk, 9.0)  # 两句都等摸头那句说完才补上
    assert "红包里是个小铃铛" in stage.pet_lines
    assert "置办了一袋饺子" in stage.pet_lines
    assert goods.red_packets == ["bell"] and goods.spring_goods == ["dumplings"]

    # 同一天再摸、再聊：不再有
    sim.pet(66, 98)
    sim.note_chat(clk())
    sim.note_chat(clk())
    run(sim, clk, 9.0)
    assert goods.red_packets == ["bell"] and goods.spring_goods == ["dumplings"]

    # 只聊天不摸头：置办年货，不拆红包
    sim.pause()
    clk.now = _at(2, 6)
    sim.resume(clk())
    sim.note_chat(clk())
    run(sim, clk, 9.0)
    assert goods.spring_goods == ["dumplings", "lantern"] and goods.red_packets == ["bell"]

    # 只摸头不聊天：两个都有
    sim.pause()
    clk.now = _at(2, 7)
    sim.resume(clk())
    sim.pet(66, 98)
    run(sim, clk, 9.0)
    assert goods.spring_goods == ["dumplings", "lantern", "couplets"]
    assert goods.red_packets == ["bell", "ribbon"]
    assert sim.bond.points > bond_before  # 过年只有进账，没有损失
    assert sim.mood.current(clk()) != "sulking"

    # 红包只发到初三；年货整个年味期都有
    sim.pause()
    clk.now = _at(2, 10)  # 初五
    sim.resume(clk())
    sim.pet(66, 98)
    run(sim, clk, 9.0)
    assert len(goods.red_packets) == 2 and len(goods.spring_goods) == 4


def test_five_is_the_limit_and_an_unfilled_list_costs_nothing():
    sim, clk, stage, bus = make(_at(1, 26))
    goods = sim.festivals
    lines = []
    for day in range(26, 31):  # 五天，每天置办一样
        lines.append(goods.collect_spring_good(_at(1, day)))
    assert lines == [
        "置办了一袋饺子",
        "买了一盏小灯笼",
        "写了一副春联",
        "囤了一罐糖",
        "挑了一筐橘子",
    ]
    assert goods.collect_spring_good(_at(2, 1)) is None  # 攒满了，不再发
    pocket = goods.pocket("zh")
    assert [name for _emoji, name in pocket] == [
        "一袋饺子",
        "小灯笼",
        "一副春联",
        "一罐糖",
        "一筐橘子",
    ]
    assert all(emoji for emoji, _name in pocket)

    # 一天都没赶上置办（年味期过完了才来）：什么都不会少
    sim, clk, stage, bus = make(_at(2, 21))
    before = sim.bond.points
    assert sim.festivals.collect_spring_good(clk()) is None
    assert sim.festivals.open_red_packet(clk()) is None
    sim.pet(66, 98)
    run(sim, clk, 5.0)
    assert sim.bond.points > before
    assert sim.mood.current(clk()) != "sulking"
    assert sim.festivals.pocket("zh") == []


# ---------------------------------------------------------------- 来回改系统时间
def test_moving_the_clock_forward_mid_scene_shelves_it_instead_of_getting_stuck():
    sim, clk, stage, bus = make(_at(1, 30))
    events = []
    bus.subscribe_all(lambda event: events.append(event.type))
    beat = sim.story.find("ch2_blank")
    assert sim.start_scene(beat, clk())
    run(sim, clk, 1.5)
    assert sim.in_scene

    clk.now = _at(2, 1)  # 放到一半，日期被往后拨了两天（或者电脑睡了两天）
    run(sim, clk, 1.0)
    assert not sim.in_scene  # 没卡在剧情里
    assert sim.state in ("idle", "walk") and not sim.choice_pending
    assert not stage.on_stage  # 配角也走了
    assert "pet.story_cancelled" in events
    assert beat.id not in sim.story.seen  # 不算看过：以后还会放

    # 重新放得起来，放完只记一次、纪念物只给一次
    stage.pet_lines.clear()
    given = []
    bus.subscribe("pet.item_given", lambda event: given.append(event.data.get("item")))
    assert sim.start_scene(beat, clk())
    play(sim, clk, choose="write")
    assert beat.id in sim.story.seen and beat.id in sim.story.seen_at
    assert given == ["blank_paper"]
    due = sim.story_due("rest", clk())
    assert due is None or due.id != "ch2_report"  # 隔天的那封还没到日子


def test_moving_the_clock_back_and_forth_never_hands_out_duplicates():
    sim, clk, stage, bus = make(_at(1, 30))
    events = []
    bus.subscribe_all(lambda event: events.append(event.type))
    for day in (30, 28, 2, 27, 2, 28, 1):  # 把日期来回拨七天
        clk.now = _at(1, day, 15)
        run(sim, clk, 0.3)
        sim.pet(66, 98)  # 摸一下、聊几句
        for _ in range(3):
            sim.note_chat(clk())
        run(sim, clk, 8.0)
    assert "pet.clock_shifted" in events  # 往回拨的那几次都被认出来了
    assert not sim.in_scene and not sim.is_paused
    goods = sim.festivals
    assert len(goods.spring_goods) == len(set(goods.spring_goods)) <= 5
    assert len(goods.red_packets) == len(set(goods.red_packets)) <= 5
    # 存一次盘再读回来，还是这几样
    restored = FestivalEngine(enabled=True)
    restored.load_dict(goods.to_dict())
    assert restored.spring_goods == goods.spring_goods
    assert restored.red_packets == goods.red_packets


# ---------------------------------------------------------------- 关掉节日模式
def test_turning_festivals_off_leaves_no_decoration_no_story_and_no_leftover_animation():
    sim, clk, stage, bus = make(_at(2, 5), stories=SPRING_ONLY)
    goods = sim.festivals
    assert goods.accessory(clk()) == "red_scarf"
    assert goods.effects(clk()) == ("lantern", "fu_sticker")
    assert goods.idle_actions(clk()) == ("sweep",)
    assert goods.menu_foods(clk()) == [
        ("fish", "一条鱼"),
        ("tangyuan", "一碗汤圆"),
        ("dumpling", "一盘饺子"),
    ]
    assert sim.story_due("rest", clk()).id == "spring_eve"

    goods.set_enabled(False)
    assert goods.accessory(clk()) is None  # 不戴围巾
    assert goods.effects(clk()) == ()  # 灯笼、福字都撤了
    assert goods.idle_actions(clk()) == ()  # 也不扫尘了
    assert goods.menu_foods(clk()) == []
    assert sim.story_due("rest", clk()) is None  # 节日篇不放了
    assert sim.feed("fish", clk()) is False
    assert sim.festival_lines(clk()) is False
    assert sim.festival_reaction(_at(2, 10)) is False
    sim.pet(66, 98)
    sim.note_chat(clk())
    run(sim, clk, 9.0)
    assert goods.spring_goods == [] and goods.red_packets == []  # 不置办、不拆包


# ---------------------------------------------------------------- 年味期的小动作
def test_sweeping_is_only_offered_during_the_season():
    goods = FestivalEngine()
    assert goods.idle_actions(_at(1, 25)) == ()  # 年味还没到
    assert goods.idle_actions(_at(1, 26)) == ("sweep",)
    assert goods.idle_actions(_at(2, 20)) == ("sweep",)
    assert goods.idle_actions(_at(2, 21)) == ()  # 过完年撤掉
    goods.set_enabled(False)
    assert goods.idle_actions(_at(2, 1)) == ()


def test_sweeping_is_drawn_like_any_other_idle_action():
    def sample(extra, seed=3, close=False):
        sched = IdleActionScheduler(rng=random.Random(seed))
        started, now = [], 0.0
        for _ in range(300):  # 300 次发呆
            for _tick in range(50):  # 每次发呆三秒半
                now += 0.07
                _state, action = sched.tick("idle", now, extra, close)
                if action:
                    started.append(action)
            now += 1.0
            sched.tick("walk", now, extra, close)  # 走两步，下一次发呆重新抽
        return started

    plain = sample((), close=True)
    assert plain and set(plain) <= set(IDLE_ACTIONS)  # 平时没有扫尘
    # 刚来的那几天只有三个动作可抽（追蝴蝶要熟络之后才有）：扫尘占三分之一上下
    season = sample(("sweep",))
    swept = season.count("sweep")
    assert 0.15 <= swept / len(season) <= 0.5, (swept, len(season))
    # 熟了之后四个动作一视同仁：扫尘占四分之一上下。不是每次发呆都扫，也不会一次都不出
    familiar = sample(("sweep",), close=True)
    swept = familiar.count("sweep")
    assert 0.1 <= swept / len(familiar) <= 0.4, (swept, len(familiar))

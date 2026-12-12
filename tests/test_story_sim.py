"""第三段小故事落到行为层是什么样：只在黄昏讲、一天隔一天、够熟了才讲最后那段；
你中途走开的那一段，下一段开讲前先补一句；它有事没告诉你的时候，傍晚朝屏幕那边
听一听。故事数据本身的校验在 test_story.py，这里看的是 sim 拿着这一章跑起来的样子。"""

from __future__ import annotations

import random
import time

from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.story import StoryPlayer, load_stories
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus

BOUNDS = Bounds(0, 1919, 1079)
NO_NAPS = {
    "behavior": {"nap_chance": 0.0, "achievements_enabled": False},  # 小徽章不在这些测试管
    "sleep": {"idle_sleep_sec": 0},
}  # 不打盹、不自己睡
CHAPTER = tuple(story for story in load_stories(lang="zh") if story.id == "ch3")
FAMILIAR = 600  # 羁绊到「眼熟」要的点数


def _at(month, day, hour=17, minute=0, year=2027) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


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
        self.pet_lines: list = []

    def say(self, text: str) -> None:
        self.pet_lines.append(text)

    def call(self) -> None:
        pass

    def npc_enter(self, npc: str) -> int:
        return 40

    def npc_say(self, npc: str, text: str) -> None:
        pass

    def npc_exit(self, npc: str) -> None:
        pass


def make(now: float, stories=CHAPTER):
    clk = Clock(now)
    stage = Stage()
    sim = PetSim(
        sink=stage,
        bus=EventBus(),
        rng=random.Random(11),
        clock=clk,
        config=config_from_dict(NO_NAPS, env={}),
        story=StoryPlayer(stories),
        festivals=FestivalEngine(enabled=True),
    )
    sim.adopted_at = "2020-01-01T09:00:00"  # 领养很久了：只看别的条件
    return sim, clk, stage


def travel(sim, clk, now: float) -> None:
    """时间直接跳到 ``now``（电脑合上一夜、主循环停了）。不能只拨钟：那一拍会被当成
    「隔了很久才来一拍」，正在放的剧情就先搁下了。"""
    sim.pause()
    clk.now = now
    sim.resume(now)


def run(sim, clk, seconds: float, idle: float = 5.0) -> None:
    """主循环照常跑 ``seconds`` 秒。"""
    for _ in range(int(round(seconds / 0.07))):
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, idle)


def finish(sim, clk, choose=None) -> None:
    """把正在放的这一段放完（停在选项上就按 ``choose`` 点一个）。"""
    for _ in range(6000):
        if not sim.in_scene:
            break
        if sim.choice_pending:
            assert sim.choose(choose, clk())
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, 5.0)
    assert not sim.in_scene, "这一段放了七分钟还没完"


def play(sim, clk, beat_id: str, choose=None) -> None:
    """把 ``beat_id`` 这一段从头放完。"""
    assert sim.start_scene(sim.story.find(beat_id), clk())
    finish(sim, clk, choose)
    assert beat_id in sim.story.seen


def show_the_whole_chapter(sim, clk) -> None:
    """三天黄昏，三段都好好看完。"""
    for day, beat, choice in ((1, "ch3_left", None), (2, "ch3_name", "no")):
        travel(sim, clk, _at(3, day))
        play(sim, clk, beat, choice)
    sim.bond.points = FAMILIAR
    travel(sim, clk, _at(3, 3))
    play(sim, clk, "ch3_secret", "wait")


def mystery_open(now: float):
    """三段都看完了，最后那段留了个尾巴：它有事没告诉你。"""
    sim, clk, stage = make(_at(3, 1))
    show_the_whole_chapter(sim, clk)
    clk.now = now
    sim.set_state("idle", duration=600.0)
    sim._level_up_check(clk())
    sim._level_line = None  # 升级那句不在这些测试里管
    sim.BEDTIME_CARE_PROBE_SEC = 0.0  # 每一拍都看一眼
    sim.SIGNAL_CHANCE = 1.0  # 该听的时候一定听
    stage.pet_lines.clear()
    return sim, clk, stage


# ---------------------------------------------------------------- 黄昏、隔一天、够熟
def test_the_chapter_is_told_at_dusk_one_day_after_another():
    sim, clk, stage = make(_at(3, 1, 15))
    assert sim.story_due("rest", clk()) is None, "下午三点：光还不对"
    travel(sim, clk, _at(3, 1, 21, 30))
    assert sim.story_due("rest", clk()) is None, "天黑透了也不讲"
    travel(sim, clk, _at(3, 1, 16, 30))
    assert sim.story_due("rest", clk()).id == "ch3_left", "黄昏了：先讲第一段"
    play(sim, clk, "ch3_left")
    assert stage.pet_lines[0] == "这时候的光最好"

    assert sim.story_due("rest", clk()) is None, "同一天不讲第二段"
    travel(sim, clk, _at(3, 2, 10))
    assert sim.story_due("rest", clk()) is None, "第二天白天也不讲"
    travel(sim, clk, _at(3, 2))
    assert sim.story_due("rest", clk()).id == "ch3_name", "隔了一天，黄昏接着讲"
    play(sim, clk, "ch3_name", "no")
    assert "ch3_unknown" in sim.story.flags and "ch3_familiar" not in sim.story.flags

    travel(sim, clk, _at(3, 3))
    assert sim.story_due("rest", clk()) is None, "还没那么熟：最后那段先留着"
    sim.bond.points = FAMILIAR
    assert sim.story_due("rest", clk()).id == "ch3_secret"
    play(sim, clk, "ch3_secret", "wait")
    assert "ch3_waited" in sim.story.flags
    assert sim.story_due("rest", clk()) is None, "这一章讲完了"
    assert sim.story.replayable() == tuple(sim.story.find(b) for b in sim.story.seen)
    assert [b.id for b in sim.story.replayable()] == ["ch3_left", "ch3_name", "ch3_secret"]


def test_a_walk_away_from_one_beat_is_summed_up_before_the_next():
    sim, clk, stage = make(_at(3, 1))
    play(sim, clk, "ch3_left")  # 这一段好好看完了
    travel(sim, clk, _at(3, 2))
    sim.start_scene(sim.story.find("ch3_name"), clk())
    assert sim.interrupt(clk()), "你点了菜单：这一段就算跳过了"
    assert sim.story.skipped == ["ch3_name"] and "ch3_name" in sim.story.seen

    sim.bond.points = FAMILIAR
    travel(sim, clk, _at(3, 3))
    assert sim.story_due("rest", clk()).id == "ch3_secret", "跳过的那一段不挡后面的"
    stage.pet_lines.clear()
    assert sim.start_scene(sim.story.find("ch3_secret"), clk())
    assert stage.pet_lines == ["有人喊了个名字，叫阿回"], "开讲之前，先补一句上一段讲了什么"
    assert sim._scene_prologue == [] and sim.story.playing.id == "ch3_secret"
    for _ in range(6000):
        if len(stage.pet_lines) >= 2:
            break
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, 5.0)
    assert stage.pet_lines[1] == "那个名字，我想起来了", "补完了接着讲正片"
    assert sim.story.skipped == ["ch3_name"], "还在讲：先记着"
    finish(sim, clk, "ask")
    assert sim.story.skipped == [] and "skipped" not in sim.story.progress(), "补过了就翻篇"
    assert sim.progress_dirty


def test_replaying_what_you_missed_means_there_is_nothing_to_catch_up_on():
    sim, clk, stage = make(_at(3, 1))
    sim.start_scene(sim.story.find("ch3_left"), clk())
    sim.interrupt(clk())
    assert sim.story.skipped == ["ch3_left"]
    assert sim.replay_story("ch3_left", clk())
    assert stage.pet_lines[-1] == "这时候的光最好", "回看直接从头放，前面不用补"
    finish(sim, clk)
    assert sim.story.skipped == [] and sim.progress_dirty
    travel(sim, clk, _at(3, 2))
    sim.start_scene(sim.story.find("ch3_name"), clk())
    assert stage.pet_lines[-1] == "又来了，那个声音"


def test_a_scene_shelved_for_later_still_gets_its_recap_when_it_comes_back():
    sim, clk, stage = make(_at(3, 1))
    sim.start_scene(sim.story.find("ch3_left"), clk())
    sim.interrupt(clk())
    travel(sim, clk, _at(3, 2))
    sim.start_scene(sim.story.find("ch3_name"), clk())
    assert stage.pet_lines[-1] == "前几天黄昏，我总往左边看"
    sim.set_focus_manual(True, clk())  # 你要开始专注了：这一段先搁下
    assert not sim.in_scene and sim.story.skipped == ["ch3_left"]
    assert "ch3_name" not in sim.story.seen, "搁下的不算看过"
    sim.set_focus_manual(False, clk())
    assert sim.story_due("rest", clk()).id == "ch3_name", "以后还会排上"
    stage.pet_lines.clear()
    sim.start_scene(sim.story.find("ch3_name"), clk())
    assert stage.pet_lines == ["前几天黄昏，我总往左边看"], "这一段还没讲：前情照补"


def test_the_recap_of_a_recap_is_not_repeated():
    sim, clk, stage = make(_at(3, 1))
    sim.start_scene(sim.story.find("ch3_left"), clk())
    sim.interrupt(clk())  # 第一段跳过
    for day in (2, 3):
        travel(sim, clk, _at(3, day))
        sim.start_scene(sim.story.find("ch3_name"), clk())
        if day == 2:
            assert stage.pet_lines[-1] == "前几天黄昏，我总往左边看"
            run(sim, clk, 1.0)  # 这句前情说完了，正片刚开始……
        sim.interrupt(clk())  # ……你又走开了
    assert sim.story.skipped == ["ch3_name"], "第一句前情补过了，不再翻旧账"
    sim.bond.points = FAMILIAR
    travel(sim, clk, _at(3, 4))
    stage.pet_lines.clear()
    sim.start_scene(sim.story.find("ch3_secret"), clk())
    assert stage.pet_lines == ["有人喊了个名字，叫阿回"]


# ---------------------------------------------------------------- 有事没告诉你
def test_with_something_unsaid_it_listens_toward_the_edge_of_the_screen():
    sim, clk, stage = mystery_open(_at(3, 4, 17, 30))
    sim.dir, sim.flip = 1, False
    run(sim, clk, 2.0)
    assert sim._signal_count == 1
    assert sim.overlay == "listen" and (sim.dir, sim.flip) == (-1, True), "朝屏幕左边听一听"
    assert sim.state == "idle" and stage.pet_lines == [], "只是画面：不说话、不动状态机"
    run(sim, clk, 5.0)
    assert sim.overlay != "listen", "听一会儿就回到平时的样子"


def test_the_listening_keeps_to_dusk_and_to_a_few_times_a_day():
    sim, clk, stage = mystery_open(_at(3, 4, 16, 30))
    for hour, minute, expected in [
        (16, 59, 0),
        (17, 0, 1),
        (17, 29, 1),  # 回回隔着半小时以上
        (17, 31, 2),
        (18, 2, 3),
        (18, 33, 3),  # 一天最多三回
        (19, 59, 3),
    ]:
        travel(sim, clk, _at(3, 4, hour, minute))
        run(sim, clk, 2.0)
        assert sim._signal_count == expected, (hour, minute)
    travel(sim, clk, _at(3, 5, 17))
    run(sim, clk, 2.0)
    assert sim._signal_count == 1, "新的一天"
    sim, clk, stage = mystery_open(_at(3, 4, 20, 30))
    run(sim, clk, 2.0)
    assert sim._signal_count == 0 and sim.overlay != "listen", "过了那段时间就不做"


def test_the_listening_needs_you_there_and_it_awake():
    sim, clk, stage = mystery_open(_at(3, 4, 17, 30))
    run(sim, clk, 2.0, idle=900.0)
    assert sim._signal_count == 0, "你不在电脑前，听给谁看"
    sim.set_focus_manual(True, clk())
    run(sim, clk, 2.0)
    assert sim._signal_count == 0, "专注里它在角落看书"
    sim.set_focus_manual(False, clk())
    sim.set_state("sleep", kind="manual", announce=False)
    run(sim, clk, 2.0)
    assert sim._signal_count == 0
    sim.set_state("idle", duration=600.0)
    sim.pick_up()
    run(sim, clk, 2.0)
    assert sim._signal_count == 0, "被拎着的时候不听"


def test_the_listening_stops_once_the_mystery_is_answered():
    sim, clk, stage = mystery_open(_at(3, 4, 17, 30))
    sim.story.seen.append("ch4_first_word")
    run(sim, clk, 2.0)
    assert sim._signal_count == 0 and sim.overlay != "listen", "下一章讲开了，就不用再听"


def test_no_listening_before_the_last_beat_of_the_chapter():
    sim, clk, stage = make(_at(3, 1))
    play(sim, clk, "ch3_left")
    travel(sim, clk, _at(3, 2))
    play(sim, clk, "ch3_name", "no")
    travel(sim, clk, _at(3, 4, 17, 30))
    sim.set_state("idle", duration=600.0)
    sim.SIGNAL_CHANCE = 1.0
    sim.BEDTIME_CARE_PROBE_SEC = 0.0
    run(sim, clk, 2.0)
    assert sim._signal_count == 0, "尾巴还没留下：它没有什么瞒着你"

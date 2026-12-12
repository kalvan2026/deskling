"""专注模式、回来仪式、深夜作息、时钟保护，落在 PetSim 上的整合测试。

respond.py / pomodoro.py / memory.py 各自的算法在别的文件里单测；这里看的是
它们接到桌宠身上之后一拍一拍推出来对不对，外加存档和事件总线的几处约定。
时间全部用固定时间戳和假时钟，基准固定在某个周三的正午；键鼠空闲探测器
由测试给数，不碰真实系统。
"""

from __future__ import annotations

import ast
import inspect
import json
import random
import re
import time
from pathlib import Path

import pytest
from conftest import Clock, Recorder, drive

from deskling.behavior.lines import shared_lines
from deskling.behavior.memory import MemoryStore
from deskling.behavior.respond import KIND_AUTO, ResponsePolicy
from deskling.behavior.signals import OwnerContext
from deskling.behavior.sim import BODY_SPOT, Bounds, PetSim
from deskling.behavior.story import StoryPlayer, parse_story
from deskling.characters import default
from deskling.core import events as events_module
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.layout import BUBBLE_AREA
from deskling.state.store import PetState

ROOT = Path(__file__).resolve().parent.parent
SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1
DAY = 86400
CARE = shared_lines("zh")
OWNER_BACK = tuple(default().lines.owner_back)  # 主人离开后回来，它醒来说的那几句
NO_RANDOM_CALLS = {"behavior": {"random_call_interval": 86400}}  # 和叫声无关的用例把它关远


def at(year, month, day, hour, minute=0, second=0):
    """本地时间的某个时刻。"""
    return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))


NOON = at(2027, 1, 13, 12)  # 周三正午


def context(state):
    """主人状态的快照：不是深夜，手正搭在键鼠上。"""
    return OwnerContext(state, "afternoon", False, 0.0)


class Stage(Recorder):
    """接住话和叫声，把事件总线上的事件按顺序记下来，另外记下每一句、每一声的时刻。"""

    def __init__(self):
        super().__init__()
        self.events = []
        self.spoken = []  # (时刻, 台词, 是不是它自己主动说的)
        self.call_at = []
        self.sim = None

    def say(self, text):
        super().say(text)
        now = self.sim._now
        self.spoken.append((now, text, self.sim.policy.seen_today(text, now)))

    def call(self):
        super().call()
        self.call_at.append(self.sim._now)

    def of(self, name):
        return [e for e in self.events if e.type == name]

    def data(self, name):
        return [e.data for e in self.of(name)]


def make_sim(clock, cfg=None, seed=7, **kwargs):
    """一只站在屏幕中间发呆的小家伙（一小时里不会自己走开）。返回 (sim, stage)。"""
    stage = Stage()
    bus = EventBus()
    bus.subscribe_all(stage.events.append)
    sim = PetSim(
        config=config_from_dict(cfg or {}, env={}),
        sink=stage,
        bus=bus,
        rng=random.Random(seed),
        clock=clock,
        **kwargs,
    )
    stage.sim = sim
    sim.PAUSE_CHANCE = 0.0  # 不许随机停下：它自己冒出来的闲话不混进来
    sim.FETCH_CHANCE = 0.0  # 也不叼东西回来（那一套在 test_fetch.py）
    sim.place_at(960, FLOOR)
    sim.set_state("idle", duration=3600, now=clock())
    return sim, stage


def tick(sim, clock, seconds, step=0.2, idle=0.0, watch=None):
    """一拍一拍地推若干秒，每拍记下 ``watch(sim)``。给要看「中间出现过什么」的用例用。"""
    seen = []
    for _ in range(int(round(seconds / step))):
        clock.advance(step)
        sim.step(clock(), SCREEN, idle)
        seen.append(watch(sim) if watch is not None else None)
    return seen


def leave_and_return(sim, clock, away):
    """主人离开 ``away`` 秒再回来：先把时钟拨过去、让它自己发觉你走开并睡下，
    再过一秒碰一下键鼠。它算出来的离开时长正好是 ``away`` + 这一秒。
    睡下时说的那句不算，回来之后的话和事件从零开始记。"""
    clock.advance(away)
    sim.step(clock(), SCREEN, away)  # 键鼠闲了这么久：它睡下等你
    clock.advance(1.0)
    sim._sink.spoken.clear()
    sim._sink.said.clear()
    sim._sink.events.clear()
    sim.step(clock(), SCREEN, 0.5)  # 你回来了


def back_lines(stage):
    """回来之后说的话里，去掉那句招呼，剩下的都是仪式里的话。"""
    return [line for line in stage.said if line not in OWNER_BACK]


# ---------------------------------------------------------------- 连着过一天
class TestADayInTheLife:
    def test_no_auto_line_is_repeated_within_a_day(self):
        """连着推 24 小时（主人在场，一步 0.2 秒）：它自己主动说的话同一天里不重复，
        任何滚动的一小时里不超过两句，夜深之后只剩劝你睡的那几句，也不叫。"""
        clock = Clock(at(2027, 1, 13, 4))  # 周三凌晨四点，到次日凌晨四点
        sim, stage = make_sim(clock, seed=11)
        sim.PAUSE_CHANCE = PetSim.PAUSE_CHANCE  # 按平时的节奏走、停、打盹
        sim.set_state("walk", now=clock())
        tick(sim, clock, 24 * 3600, step=0.2)

        auto = [(t, line) for t, line, is_auto in stage.spoken if is_auto]
        assert len(auto) >= 5, f"一天下来它总该主动说上几句：实际 {len(auto)} 句 {auto}"
        by_day = {}
        for t, line in auto:
            by_day.setdefault((sim.policy.day_key(t), line), []).append(t)
        repeated = {key: len(ts) for key, ts in by_day.items() if len(ts) > 1}
        assert repeated == {}, f"同一天里把同一句话说了不止一遍：{repeated}"

        times = sorted(t for t, _ in auto)
        busiest = max(sum(1 for u in times if t <= u < t + 3600) for t in times)
        assert busiest <= 2, f"滚动的一小时里最多两句主动的话，实际 {busiest} 句"

        bedtime = set(CARE.care_lines("bedtime"))
        late = [line for t, line in auto if sim.policy.is_past_bedtime(t)]
        assert late, "夜深之后总该劝过你一次"
        strays = [line for line in late if line not in bedtime]
        assert strays == [], f"过了就寝时间只剩劝你睡的那几句，别的不说：多出来 {strays}"

        noisy = [t for t in stage.call_at if sim.policy.is_past_bedtime(t)]
        assert noisy == [], "夜深之后它自己不叫"
        naps = [t for t, line in auto if line in bedtime]
        assert min(b - a for a, b in zip(naps, naps[1:])) >= 1800, "劝你睡最多半小时一次"

    def test_it_sleeps_through_the_small_hours(self):
        """凌晨两点多到快七点，每一分钟看一眼都在睡着，而且是「夜里自己先睡」的那一种。"""
        clock = Clock(at(2027, 1, 13, 2, 5))
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        drive(sim, clock, SCREEN, 10, step=1.0)  # 两点多了：头几秒里就躺下
        awake_at = []
        last_minute = None
        dawn = at(2027, 1, 13, 6, 55)
        for _ in range(int(round((dawn - clock()) / 0.5))):
            clock.advance(0.5)
            sim.step(clock(), SCREEN, 0.0)
            lt = time.localtime(clock())
            if lt.tm_min != last_minute:  # 每分钟采样一次
                last_minute = lt.tm_min
                if not (sim.state == "sleep" and sim.sleep_kind == "night"):
                    awake_at.append(time.strftime("%H:%M", lt))
        assert clock() == dawn, "推到 06:55 为止"
        assert awake_at == [], f"天亮之前它该一直睡着，醒着的时刻：{awake_at}"


# ---------------------------------------------------------------- 专注模式
class TestFocusMode:
    def _restless(self, clock):
        """一只爱叫、爱打盹的小家伙：不专注的话，这十分钟里它一定会出声。"""
        sim, stage = make_sim(
            clock, cfg={"behavior": {"random_call_interval": 0, "nap_chance": 1.0}}
        )
        sim.PAUSE_CHANCE = PetSim.PAUSE_CHANCE
        sim.place_at(1500, FLOOR)
        return sim, stage

    def test_working_for_a_while_makes_it_quiet_in_the_corner(self):
        clock = Clock(NOON)
        sim, stage = self._restless(clock)
        sim.apply_context(context("focusing"), clock())
        assert sim.focus_mode and sim.is_quiet
        assert stage.data("pet.focus_changed") == [{"on": True}]
        xs = tick(sim, clock, 600, step=0.2, watch=lambda s: s.x)
        overlays = set(tick(sim, clock, 1, step=0.2, watch=lambda s: s.overlay))
        assert stage.said == [], f"专注的十分钟里它不该主动冒泡：实际说了 {stage.said}"
        assert stage.calls == 0, f"专注模式里不叫：实际叫了 {stage.calls} 声"
        corner = SCREEN.right - PetSim.FOCUS_CORNER_MARGIN
        assert abs(xs[-1] - corner) <= 8, f"期望停到右下角（x≈{corner}），实际 x={xs[-1]}"
        assert len(set(xs[-1500:])) == 1, "最后五分钟它一直待在下角，没走动"
        assert overlays <= {"read", None} and "read" in overlays, "待在下角看书"

        # 对照：同一只不开专注，这十分钟里会叫出声
        control_clock = Clock(NOON)
        control, control_stage = self._restless(control_clock)
        tick(control, control_clock, 600, step=0.2)
        assert control_stage.calls > 0, "不开专注的同一只，十分钟里会叫"

    def test_you_can_still_pat_it_and_talk_to_it(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.apply_context(context("focusing"), clock())
        drive(sim, clock, SCREEN, 20, step=0.5)
        assert stage.said == []
        sim.pet(BODY_SPOT[0], BODY_SPOT[1])
        assert len(stage.said) == 1 and stage.calls == 1, "摸一下：一句话、叫一声，照常"
        assert len(sim.hearts) >= 3, "爱心照冒"
        sim.speak_random("user", clock())
        assert len(stage.said) == 2, "你找它说话，它回你"
        assert sim.focus_mode, "摸一摸、说说话都不打断专注"
        drive(sim, clock, SCREEN, 10, step=0.5)
        assert len(stage.said) == 2, "之后还是安静的"

    def _flag_keeper(self, clock, cfg=None):
        """看过「同行」的一只，已经站在屏幕右下角（守旗的地方，省得走过去）。"""
        player = StoryPlayer([], progress={"seen": ["ch5_time", "ch5_watch"]})
        sim, stage = make_sim(clock, cfg=cfg, story=player)
        sim.place_at(SCREEN.right - PetSim.FOCUS_CORNER_MARGIN, FLOOR)
        return sim, stage

    def test_after_the_together_story_it_keeps_a_flag_while_focusing(self):
        """「同行」看完：专注时守着一面小旗子，偶尔抬头张望，不再看书。"""
        clock = Clock(NOON)
        sim, stage = self._flag_keeper(clock, cfg=NO_RANDOM_CALLS)
        sim.apply_context(context("focusing"), clock())
        overlays = set(tick(sim, clock, 300, step=1.0, watch=lambda s: s.overlay))
        assert "guard" in overlays, "守着旗"
        assert None in overlays, "偶尔抬头张望"
        assert "read" not in overlays, "说好了守旗，就不再看书"

    def test_without_the_story_it_still_reads_while_focusing(self):
        """还没看到那一段（或者只答应了还没做起来）：专注时照旧看书。"""
        clock = Clock(NOON)
        player = StoryPlayer([], progress={"seen": ["ch5_time"]})
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS, story=player)
        sim.place_at(SCREEN.right - PetSim.FOCUS_CORNER_MARGIN, FLOOR)
        sim.apply_context(context("focusing"), clock())
        overlays = set(tick(sim, clock, 300, step=1.0, watch=lambda s: s.overlay))
        assert "guard" not in overlays and "read" in overlays

    def test_the_switch_turns_the_flag_off(self):
        """设置里关掉守旗：看过剧情也还是看书。"""
        clock = Clock(NOON)
        sim, stage = self._flag_keeper(clock, cfg={"behavior": {"flag_guard": False}})
        sim.apply_context(context("focusing"), clock())
        overlays = set(tick(sim, clock, 300, step=1.0, watch=lambda s: s.overlay))
        assert "guard" not in overlays and "read" in overlays

    def test_turning_the_switch_off_mid_focus_puts_the_flag_away(self):
        """专注守着旗的时候把开关关掉：旗当下收了，接着看书。"""
        clock = Clock(NOON)
        sim, stage = self._flag_keeper(clock, cfg=NO_RANDOM_CALLS)
        sim.apply_context(context("focusing"), clock())
        tick(sim, clock, 6, step=1.0)
        assert sim.overlay == "guard", "这一刻正守着旗"
        sim.apply_config(config_from_dict({"behavior": {"flag_guard": False}}, env={}))
        assert sim.overlay is None, "旗当下收了"
        overlays = set(tick(sim, clock, 300, step=1.0, watch=lambda s: s.overlay))
        assert "guard" not in overlays and "read" in overlays, "接着看书"

    def test_leaving_focus_puts_the_flag_away(self):
        """退出专注：旗收了，回到平常的节奏。"""
        clock = Clock(NOON)
        sim, stage = self._flag_keeper(clock, cfg=NO_RANDOM_CALLS)
        sim.apply_context(context("focusing"), clock())
        tick(sim, clock, 6, step=1.0)
        assert sim.overlay == "guard"
        sim.apply_context(context("active"), clock())
        assert sim.overlay is None
        assert not sim.is_quiet

    def test_the_manual_switch_can_force_focus_on(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock)
        assert sim.set_focus_manual(True, clock()) is True, "托盘上打开专注：现在就在专注模式里"
        assert sim.focus_mode and sim.is_quiet
        assert stage.data("pet.focus_changed") == [{"on": True}]
        assert sim.set_focus_manual(False, clock()) is False
        assert not sim.focus_mode
        assert stage.data("pet.focus_changed") == [{"on": True}, {"on": False}]

    def test_manual_off_overrides_auto_until_you_stop(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock)
        sim.apply_context(context("focusing"), clock())
        assert sim.focus_mode
        assert sim.set_focus_manual(False, clock()) is False, "你说这一次先不专注"
        assert not sim.focus_mode, "正在自动专注，托盘上关掉：立刻退出来"
        assert stage.data("pet.focus_changed")[-1] == {"on": False}
        drive(sim, clock, SCREEN, 30, step=1.0)
        sim.apply_context(context("focusing"), clock())
        assert not sim.focus_mode, "你还在工作，也听你的：先不专注"
        sim.apply_context(context("active"), clock())
        assert not sim.focus_mode
        sim.apply_context(context("focusing"), clock())
        assert sim.focus_mode, "停下手里的活之后，自动判断回来了"

    def test_manual_off_is_handed_back_when_you_stop(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock)
        assert sim.set_focus_manual(False, clock()) is False, "本来就没在专注：照旧"
        sim.apply_context(context("focusing"), clock())
        assert not sim.focus_mode, "你先说了不专注：自动判断让路"
        sim.apply_context(context("active"), clock())
        assert not sim.focus_mode
        sim.apply_context(context("focusing"), clock())
        assert sim.focus_mode, "停下过一次，之后自动判断恢复"

    def test_none_hands_back_to_auto(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock)
        sim.set_focus_manual(True, clock())
        assert sim.focus_mode
        sim.apply_context(context("active"), clock())
        assert sim.focus_mode, "强制专注不随主人状态变"
        assert sim.set_focus_manual(None, clock()) is False, "交还给自动判断：此刻没在工作"
        sim.apply_context(context("focusing"), clock())
        assert sim.focus_mode
        sim.apply_context(context("active"), clock())
        assert not sim.focus_mode

    def test_the_setting_keeps_it_from_focusing_automatically(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg={"behavior": {"focus_mode": False}})
        sim.apply_context(context("focusing"), clock())
        assert not sim.focus_mode, "设置里关了：不自动专注"
        assert sim.set_focus_manual(True, clock()) is True, "托盘上照样能手动打开"
        assert sim.focus_mode

    def test_turning_the_setting_off_while_focusing_exits_quietly(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.apply_context(context("focusing"), clock())
        assert sim.focus_mode
        sim.apply_config(config_from_dict({"behavior": {"focus_mode": False}}, env={}))
        assert not sim.focus_mode, "设置里关掉专注模式：现在就退出来"
        assert stage.data("pet.focus_changed")[-1] == {"on": False}
        assert stage.said == [], "退出来不补一句问候"

    def test_a_focus_of_ten_minutes_ends_with_one_soft_greeting(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.apply_context(context("focusing"), clock())
        drive(sim, clock, SCREEN, 601, step=1.0)
        assert stage.said == []
        sim.apply_context(context("active"), clock())
        greetings = CARE.care_lines("focus_end")
        assert len(stage.said) == 1, f"专注满十分钟，结束时轻轻问候一句：实际 {stage.said}"
        assert stage.said[0] in greetings, f"期望是 {greetings} 里的一句，实际「{stage.said[0]}」"
        drive(sim, clock, SCREEN, 120, step=1.0)
        assert len(stage.said) == 1, "只说一次"
        # 十分钟里再专注一回：不重复问候
        sim.apply_context(context("focusing"), clock())
        drive(sim, clock, SCREEN, 300, step=1.0)
        sim.apply_context(context("active"), clock())
        drive(sim, clock, SCREEN, 10, step=1.0)
        assert len(stage.said) == 1, f"十分钟内不重复问候：实际 {stage.said}"

    def test_after_a_greeting_the_next_long_focus_is_greeted_again(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        for _ in range(2):
            sim.apply_context(context("focusing"), clock())
            drive(sim, clock, SCREEN, 601, step=1.0)
            sim.apply_context(context("active"), clock())
            drive(sim, clock, SCREEN, 5, step=1.0)
        assert len(stage.said) == 2, f"隔了十分钟的两次专注，各问候一次：实际 {stage.said}"

    @pytest.mark.parametrize("minutes", [5, 9.5])
    def test_a_short_focus_ends_without_a_greeting(self, minutes):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.apply_context(context("focusing"), clock())
        drive(sim, clock, SCREEN, minutes * 60, step=1.0)
        sim.apply_context(context("active"), clock())
        assert not sim.focus_mode
        assert stage.said == [], f"专注不到十分钟，结束时不打扰：实际 {stage.said}"

    def test_a_manual_focus_of_ten_minutes_is_greeted_too(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.set_focus_manual(True, clock())
        drive(sim, clock, SCREEN, 601, step=1.0)
        sim.set_focus_manual(False, clock())
        assert len(stage.said) == 1 and stage.said[0] in CARE.care_lines("focus_end"), (
            f"托盘上开关的一段专注，满十分钟结束也问候一句：实际 {stage.said}"
        )


# ---------------------------------------------------------------- 回来仪式
class TestReturnRitual:
    def test_back_within_ten_minutes_it_just_nods(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        leave_and_return(sim, clock, 300)
        assert len(stage.said) == 1 and stage.said[0] in OWNER_BACK, f"招呼照打：实际 {stage.said}"
        assert sim.overlay == "nod", f"走开五分钟回来：点个头。实际画面上是 {sim.overlay}"
        drive(sim, clock, SCREEN, 15, step=0.5)
        assert len(stage.said) == 1, f"只点个头，没有后续的话：实际 {stage.said}"
        assert sim.overlay is None, "点完就收"

    def test_back_after_half_an_hour_it_adds_one_summary(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        leave_and_return(sim, clock, 1800)
        naps = CARE.care_lines("return_nap")
        sim.set_state("idle", duration=120, now=clock())  # 让它站着把话说完
        drive(sim, clock, SCREEN, 5, step=0.5)
        assert back_lines(stage) and back_lines(stage)[0] in naps, (
            f"半小时回来、没跨过日落：补一句「打了个小盹」。实际 {back_lines(stage)}"
        )
        assert len(back_lines(stage)) == 1
        drive(sim, clock, SCREEN, 60, step=0.5)
        assert len(back_lines(stage)) == 1, "只补一句"

    def test_the_summary_is_one_line_with_the_hours_filled_in(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        leave_and_return(sim, clock, 2 * 3600)
        sim.set_state("idle", duration=120, now=clock())
        drive(sim, clock, SCREEN, 6, step=0.5)
        greeting = stage.said[0] if stage.said else "（没打招呼）"
        assert stage.said == [greeting, "睡了2小时，精神啦"], (
            f"两小时回来：招呼一句、总结一句（数字填好），而且只说这一遍。实际 {stage.said}"
        )

    def test_back_after_two_hours_it_walks_to_your_cursor_and_sends_hearts(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        asked = []

        def cursor():
            asked.append(1)
            return (1500, 900)

        sim.set_cursor_provider(cursor)
        leave_and_return(sim, clock, 2 * 3600)
        trail = tick(
            sim, clock, 20, step=0.2, idle=0.5, watch=lambda s: (s.x, len(s.hearts), s.overlay)
        )
        assert asked == [1], "鼠标在哪只在回来那一刻看一眼"
        arrivals = [x for x, hearts, _ in trail if hearts]
        assert arrivals, "走到鼠标旁边要比心"
        beside = 1500 - PetSim.RETURN_BESIDE_PX
        assert abs(arrivals[0] - beside) < 14, (
            f"期望停在鼠标旁边（x≈{beside}），实际 x={arrivals[0]}"
        )
        assert max(hearts for _, hearts, _ in trail) >= 6, "到了就比心：一下冒出好几个爱心"
        assert "hug" not in {overlay for _, _, overlay in trail}, "两小时还不到拥抱的程度"
        assert any(line.endswith("精神啦") for line in stage.said), "隔一句补上「睡了多久」"

    def test_back_after_three_days_it_hugs(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        leave_and_return(sim, clock, 3 * DAY)
        assert sim.overlay == "hug", f"三天回来：给一个拥抱。实际画面上是 {sim.overlay}"
        hearts = tick(sim, clock, 0.6, step=0.2, watch=lambda s: len(s.hearts))
        assert max(hearts) >= 8, "拥抱的爱心比比心多"
        tick(sim, clock, 6, step=0.2)
        assert sim.overlay is None, "抱完就收"
        assert sim.come_x is None, "不知道鼠标在哪：原地抱"

    @pytest.mark.parametrize(
        "away,tier",
        [
            (300, "short"),
            (600, "medium"),
            (1800, "medium"),
            (3600, "long"),
            (DAY, "day"),
            (3 * DAY, "day"),
        ],
    )
    def test_the_return_event_tells_how_long_you_were_away(self, away, tier):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        leave_and_return(sim, clock, away)
        (event,) = stage.of("pet.owner_returned")
        assert event.data["tier"] == tier, f"离开 {away} 秒应该是 {tier}，实际 {event.data}"
        assert event.data["away_sec"] == pytest.approx(away + 1.0), "离开时长算到回来这一秒"
        assert event.at == clock()

    def test_the_ritual_can_be_turned_off(self):
        clock = Clock(NOON)
        sim, stage = make_sim(
            clock, cfg={"behavior": {"return_ritual": False, **NO_RANDOM_CALLS["behavior"]}}
        )
        leave_and_return(sim, clock, 3 * DAY)
        assert sim.overlay is None and sim.hearts == [], "关掉回来仪式：不点头、不比心、不抱"
        assert sim.come_x is None
        sim.set_state("idle", duration=60, now=clock())
        drive(sim, clock, SCREEN, 10, step=0.5)
        assert back_lines(stage) == [], f"也不总结你不在的时候：实际 {back_lines(stage)}"


# ---------------------------------------------------------------- 深夜作息
class TestNightSchedule:
    def test_it_goes_to_sleep_at_two_and_wakes_silently_at_seven(self):
        clock = Clock(at(2027, 1, 13, 2, 5))
        cfg = {
            **NO_RANDOM_CALLS,
            "behavior": {"random_call_interval": 86400, "achievements_enabled": False},
        }
        sim, stage = make_sim(clock, cfg=cfg)  # 小徽章不在这一条管：夜里攒的话醒来也说，别混进断言
        drive(sim, clock, SCREEN, 10, step=1.0)
        assert sim.state == "sleep" and sim.sleep_kind == "night", "凌晨两点多：自己先睡"
        drive(sim, clock, SCREEN, 4 * 3600 + 50 * 60, step=2.0)  # 到 06:55
        assert sim.state == "sleep" and sim.sleep_kind == "night", "天没亮接着睡"
        drive(sim, clock, SCREEN, 6 * 60, step=2.0)  # 过了七点
        assert sim.state != "sleep", "七点以后自己醒"
        assert stage.said == [] and stage.calls == 0, (
            f"夜里入睡、天亮醒来都不出声：实际 {stage.said}"
        )

    def test_woken_by_a_pat_it_stays_up_for_five_minutes(self):
        clock = Clock(at(2027, 1, 13, 3, 0))
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        drive(sim, clock, SCREEN, 10, step=1.0)
        assert sim.state == "sleep" and sim.sleep_kind == "night"
        sim.pat(120, BUBBLE_AREA + 40, clock())
        assert sim.state != "sleep" and len(stage.said) == 1, (
            "摸醒：只说一句醒来的话，摸头那句不说（说了也被盖住）"
        )
        states = tick(sim, clock, 290, step=1.0, watch=lambda s: s.state)
        assert "sleep" not in states, "被摸醒之后，五分钟之内不再躺回去"
        tick(sim, clock, 20, step=1.0)
        assert sim.state == "sleep" and sim.sleep_kind == "night", "过了五分钟，接着睡"

    @pytest.mark.parametrize(
        "hour,minute,speed", [(14, 0, PetSim.WALK_SPEED), (23, 40, PetSim.WALK_SPEED * 0.6)]
    )
    def test_walk_speed_after_bedtime(self, hour, minute, speed):
        clock = Clock(at(2027, 1, 13, hour, minute))
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.place_at(600, FLOOR)
        sim.set_state("walk", now=clock())
        drive(sim, clock, SCREEN, 10, step=0.1)  # 一拍 0.1 秒：每拍都走满
        moved = 600 - sim.x
        assert abs(moved - speed * 10) <= 4, (
            f"{hour:02d}:{minute:02d} 十秒该走 {speed * 10:.0f} 像素，实际 {moved}"
        )

    def test_after_bedtime_only_the_occasional_reminder(self):
        clock = Clock(at(2027, 1, 13, 23, 20))
        sim, stage = make_sim(clock, cfg={"behavior": {"nap_chance": 0.0}})
        sim.PAUSE_CHANCE = PetSim.PAUSE_CHANCE  # 照常走走停停（不打盹：打盹醒来的话也占额度）
        sim.set_state("walk", now=clock())
        drive(sim, clock, SCREEN, 75 * 60, step=1.0)  # 23:20 到 00:35
        bedtime = set(CARE.care_lines("bedtime"))
        auto = [(t, line) for t, line, is_auto in stage.spoken if is_auto]
        after = [(t, line) for t, line in auto if sim.policy.is_past_bedtime(t)]
        assert len(after) >= 3, (
            f"夜深之后会劝你睡，但不是只劝一次就再也不提：实际 {[(time.strftime('%H:%M', time.localtime(t)), line) for t, line in after]}"
        )
        strays = [line for _, line in after if line not in bedtime]
        assert strays == [], f"过了就寝时间只剩劝你睡的那几句：多出来 {strays}"
        times = sorted(t for t, _ in after)
        gaps = [b - a for a, b in zip(times, times[1:])]
        assert min(gaps) >= 1800, f"「早点睡」最多半小时一次：间隔 {[round(g) for g in gaps]}"
        busiest = max(sum(1 for u in times if t <= u < t + 3600) for t in times)
        assert busiest <= 2, "每小时不超过两句"
        noisy = [t for t in stage.call_at if sim.policy.is_past_bedtime(t)]
        assert noisy == [], "夜深之后它自己不叫"

    def test_it_yawns_while_idling_after_bedtime(self):
        for hour, minute, yawns in ((14, 0, False), (23, 40, True)):
            clock = Clock(at(2027, 1, 13, hour, minute))
            sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
            overlays = set(tick(sim, clock, 180, step=1.0, watch=lambda s: s.overlay))
            if yawns:
                assert "yawn" in overlays, (
                    f"夜深了发呆时会打哈欠（画面上盖一个 yawn）：这三分钟里出现过 {overlays}"
                )
            else:
                assert "yawn" not in overlays, "还没夜深，不打哈欠"

    def test_with_the_schedule_off_late_night_is_like_daytime(self):
        clock = Clock(at(2027, 1, 13, 23, 35))
        sim, stage = make_sim(
            clock,
            cfg={
                "behavior": {
                    "bedtime_enabled": False,
                    "random_call_interval": 86400,
                    "nap_chance": 1.0,
                }
            },
        )
        sim.PAUSE_CHANCE = PetSim.PAUSE_CHANCE
        sim.set_state("walk", now=clock())
        drive(sim, clock, SCREEN, 30 * 60, step=1.0)
        bedtime = set(CARE.care_lines("bedtime"))
        assert stage.said, "关掉作息：夜里的闲话照说"
        assert not [line for line in stage.said if line in bedtime], "也不劝你睡"
        sim.set_state("idle", duration=600, now=clock())
        overlays = set(tick(sim, clock, 180, step=1.0, watch=lambda s: s.overlay))
        assert "yawn" not in overlays, "不打哈欠"
        drive(sim, clock, SCREEN, 3 * 3600, step=2.0)  # 到凌晨三点多
        kinds = set(tick(sim, clock, 600, step=1.0, watch=lambda s: s.sleep_kind))
        assert "night" not in kinds, f"关掉作息：凌晨三点不会自己先睡（出现过 {kinds}）"

    def test_with_the_schedule_off_it_walks_at_the_usual_speed(self):
        clock = Clock(at(2027, 1, 13, 23, 40))
        sim, stage = make_sim(clock, cfg={"behavior": {"bedtime_enabled": False}})
        sim.place_at(600, FLOOR)
        sim.set_state("walk", now=clock())
        drive(sim, clock, SCREEN, 10, step=0.1)
        assert abs((600 - sim.x) - PetSim.WALK_SPEED * 10) <= 4, "关掉作息：夜里的步速和白天一样"


# ---------------------------------------------------------------- 时钟保护
class TestClockProtection:
    def test_the_clock_set_back_moves_the_countdowns_with_it(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock)
        drive(sim, clock, SCREEN, 120, step=1.0)
        left = sim.state_until - clock()  # 这一轮发呆还剩这么多
        sim.policy.note_spoken("一", KIND_AUTO, clock())
        sim.policy.note_spoken("二", KIND_AUTO, clock())
        assert not sim.policy.allows(KIND_AUTO, clock()).allow, "这一小时的额度用完了"
        clock.advance(-60)  # 系统时间被拨回去一分钟
        sim.step(clock(), SCREEN, 0.0)  # 不抛异常
        assert sim.state_until - clock() == pytest.approx(left), (
            f"时针拨回去，发呆还剩的时间照旧：期望 {left}，实际 {sim.state_until - clock()}"
        )
        assert stage.data("pet.clock_shifted") == [{"seconds": -60.0}]
        assert not sim.policy.allows(KIND_AUTO, clock()).allow, "额度不该因为拨回去凭空恢复"

    def test_the_clock_set_back_keeps_the_pomodoro_countdown(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.start_pomodoro(clock())
        drive(sim, clock, SCREEN, 600, step=1.0)
        left = sim.pomodoro.remaining(clock())
        assert left == 900
        clock.advance(-60)
        sim.step(clock(), SCREEN, 0.0)
        assert sim.pomodoro.remaining(clock()) == pytest.approx(left), (
            f"番茄钟还剩的时间照旧：期望 {left}，实际 {sim.pomodoro.remaining(clock())}"
        )

    def test_a_small_set_back_is_ignored(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock)
        drive(sim, clock, SCREEN, 120, step=1.0)
        until = sim.state_until
        clock.advance(-4)  # 不到五秒：当作抖动
        sim.step(clock(), SCREEN, 0.0)
        assert stage.of("pet.clock_shifted") == [], "拨回去不到五秒不处理"
        assert sim.state_until == until

    def test_a_long_jump_cancels_the_scene_and_skips_the_time(self):
        story = parse_story(
            {
                "id": "t",
                "title": "测试",
                "beats": [
                    {
                        "id": "b1",
                        "title": "一段",
                        "scene": [{"do": "idle", "say": "第一句"}, {"do": "idle", "say": "第二句"}],
                    }
                ],
            },
            "zh",
        )
        player = StoryPlayer([story])
        clock = Clock(NOON)
        sim, stage = make_sim(clock, story=player)
        assert sim.start_scene(player.find("b1"), clock())
        drive(sim, clock, SCREEN, 1, step=0.2)
        accompanied = sim.stats.seconds()
        clock.advance(600)  # 电脑睡了十分钟
        sim.step(clock(), SCREEN, 0.0)
        assert stage.data("pet.story_cancelled") == [{"beat": "b1"}]
        assert not sim.in_scene and "b1" not in player.seen, "跳过的时间不算看过这段"
        assert sim.stats.seconds() - accompanied <= 6.1, "跳过的那十分钟不当成陪伴"

    def test_a_short_jump_does_not_cancel_the_scene(self):
        player, sim, stage, clock = self._pet_mid_scene(two_steps=True)
        clock.advance(120)  # 主循环卡了两分钟：还没到「电脑睡着了」的程度
        sim.step(clock(), SCREEN, 0.0)
        assert stage.of("pet.story_cancelled") == [] and sim.in_scene, "剧情接着放，没被打断"
        drive(sim, clock, SCREEN, 20, step=0.5)
        assert "b1" in player.seen and sim.in_scene is False

    def test_the_clock_set_back_does_not_wreck_a_scene(self):
        player, sim, stage, clock = self._pet_mid_scene(two_steps=False)
        clock.advance(-120)
        sim.step(clock(), SCREEN, 0.0)  # 不抛异常
        assert sim.in_scene and stage.of("pet.clock_shifted")
        drive(sim, clock, SCREEN, 40, step=0.5)
        assert not sim.in_scene and "b1" in player.seen, (
            "拨回去之后剧情照常放完：剩下的时长该多长还是多长，不该再多等两分钟"
        )

    @staticmethod
    def _pet_mid_scene(two_steps):
        """一只正放着一段剧情的小家伙。返回 (播放器, sim, 舞台, 时钟)。"""
        lines = [{"do": "idle", "say": "第一句"}, {"do": "idle", "say": "第二句"}]
        story = parse_story(
            {
                "id": "t",
                "title": "测试",
                "beats": [{"id": "b1", "title": "一段", "scene": lines[: 2 if two_steps else 1]}],
            },
            "zh",
        )
        player = StoryPlayer([story])
        clock = Clock(NOON)
        sim, stage = make_sim(clock, story=player)
        assert sim.start_scene(player.find("b1"), clock())
        drive(sim, clock, SCREEN, 1, step=0.2)
        assert sim.in_scene
        return player, sim, stage, clock


# ---------------------------------------------------------------- 暂停与恢复
class TestPauseAndResume:
    def test_after_resume_it_carries_on_from_where_it_stopped(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.set_state("walk", now=clock())
        drive(sim, clock, SCREEN, 5, step=0.1)
        x = sim.x
        sim.pause()
        assert sim.is_paused
        clock.advance(1800)  # 锁屏半小时，主循环停着，没有人推它
        sim.resume(clock())
        assert not sim.is_paused and sim.state == "walk"
        sim.step(clock(), SCREEN, 0.0)
        first = x - sim.x
        assert 0 <= first <= 8, f"恢复后的第一拍只迈一小步，不会一下子蹿出去：实际 {first} 像素"
        drive(sim, clock, SCREEN, 10, step=0.1)
        moved = x - sim.x
        assert 380 <= moved <= 420, f"接着按平时的步速走：十秒约 400 像素，实际 {moved}"
        assert stage.said == [], "回来这一路不冒泡"

    def test_resume_tells_it_how_long_you_were_gone(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.pause()
        clock.advance(1800)
        sim.resume(clock(), away_sec=1800)
        sim.set_state("idle", duration=60, now=clock())
        drive(sim, clock, SCREEN, 8, step=0.5, idle=0.5)
        events = stage.data("pet.owner_returned")
        assert len(events) == 1 and events[0]["tier"] == "medium", (
            f"锁屏半小时回来：迎接的那一下照常。实际事件 {events}"
        )
        assert back_lines(stage) == ["刚才打了个小盹"] or back_lines(stage) == ["眯了一小会儿"], (
            f"也补一句总结：实际 {back_lines(stage)}"
        )

    def test_resume_after_a_moment_needs_no_ritual(self):
        clock = Clock(NOON)
        sim, stage = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.pause()
        clock.advance(5)
        sim.resume(clock(), away_sec=5)
        drive(sim, clock, SCREEN, 5, step=0.5, idle=0.5)
        assert stage.of("pet.owner_returned") == [], "只离开了几秒：不必迎接"

    def test_resume_puts_off_the_scene_that_was_playing(self):
        story = parse_story(
            {
                "id": "t",
                "title": "测试",
                "beats": [
                    {
                        "id": "b1",
                        "title": "一段",
                        "scene": [{"do": "idle", "say": "第一句"}, {"do": "idle", "say": "第二句"}],
                    }
                ],
            },
            "zh",
        )
        player = StoryPlayer([story])
        clock = Clock(NOON)
        sim, stage = make_sim(clock, story=player)
        sim.start_scene(player.find("b1"), clock())
        sim.pause()
        clock.advance(600)
        sim.resume(clock())
        assert not sim.in_scene and "b1" not in player.seen, "没放完的那段以后重新讲"
        assert stage.data("pet.story_cancelled") == [{"beat": "b1"}]


# ---------------------------------------------------------------- 存档
class TestSaveFile:
    NEW_SECTIONS = ("respond", "memory", "festivals")

    def test_the_new_sections_are_written_only_when_they_have_something(self):
        empty = PetState().to_dict()
        for name in self.NEW_SECTIONS:
            assert name not in empty, f"没有东西就别写 {name} 这一段"
        policy = ResponsePolicy()
        policy.note_spoken("今天说过的一句", KIND_AUTO, NOON)
        memory = MemoryStore()
        memory.extract_and_add("我叫小林", NOON)
        state = PetState(
            respond=policy.to_dict(),
            memory=memory.to_dict(),
            festivals={"spring_goods": ["dumplings"], "season_year": 2027},
        )
        saved = json.loads(json.dumps(state.to_dict()))
        assert set(self.NEW_SECTIONS) <= set(saved)
        assert saved["memory"]["items"][0]["content"] == "小林"

    def test_round_trip(self):
        state = PetState(
            respond={"seen_day": "2027-01-13", "seen_lines": ["一", "二"]},
            memory={
                "items": [
                    {
                        "id": "m1",
                        "content": "明天要交周报",
                        "kind": "todo",
                        "created_at": NOON,
                        "last_mentioned": 0.0,
                    }
                ]
            },
            festivals={"spring_goods": ["dumplings"], "red_packets": [], "season_year": 2027},
        )
        restored = PetState.from_dict(json.loads(json.dumps(state.to_dict())))
        for name in self.NEW_SECTIONS:
            assert getattr(restored, name) == getattr(state, name), f"{name} 这一段存得下、读得回"
        assert restored.to_dict() == state.to_dict()

    def test_old_saves_still_load(self):
        flat = PetState.from_dict({"species": "duck", "sex": "m", "muted": True})
        assert (flat.character, flat.variant, flat.muted) == ("duck", "m", True)
        assert all(getattr(flat, name) == {} for name in self.NEW_SECTIONS)
        schema2 = PetState.from_dict(
            {"pet": {"character": "cat", "variant": "f"}, "sound": {"muted": False}}
        )
        assert all(getattr(schema2, name) == {} for name in self.NEW_SECTIONS), (
            "老存档缺的段补成空的"
        )

    @pytest.mark.parametrize(
        "bad", [None, "坏了", 42, [1, 2], {"respond": "不是对象", "memory": 7, "festivals": ["x"]}]
    )
    def test_bad_sections_do_not_raise(self, bad):
        state = PetState.from_dict(bad)
        assert all(getattr(state, name) == {} for name in self.NEW_SECTIONS)

    def test_what_it_said_today_is_still_known_after_a_restart(self):
        policy = ResponsePolicy()
        policy.note_spoken("一句闲话", KIND_AUTO, NOON)
        state = PetState(respond=policy.to_dict())
        again = ResponsePolicy()
        again.load_dict(PetState.from_dict(json.loads(json.dumps(state.to_dict()))).respond)
        assert again.seen_today("一句闲话", NOON + 3600), "重启之后今天说过的还是不重复"
        assert not again.seen_today("一句闲话", NOON + DAY), "过了这一天重新来"


# ---------------------------------------------------------------- 事件总线
def _emitted_event_names():
    """扫一遍源码：所有 emit("…") 里写死的事件名。"""
    names = set()
    for path in (ROOT / "src" / "deskling").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            first = node.args[0]
            fn = node.func
            called = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if (
                called == "emit"
                and isinstance(first, ast.Constant)
                and isinstance(first.value, str)
            ):
                names.add(first.value)
    return names


def _documented_event_names():
    doc = inspect.getdoc(events_module) or ""
    return set(re.findall(r"``((?:pet|owner)\.[a-z_]+)``", doc))


def test_every_event_the_code_sends_is_in_the_docstring():
    emitted = _emitted_event_names()
    documented = _documented_event_names()
    assert emitted, "总该扫到一些事件"
    assert emitted - documented == set(), (
        f"代码里发了、文档串里没列：{sorted(emitted - documented)}"
    )
    assert documented - emitted == set(), (
        f"文档串里列了、代码里没发：{sorted(documented - emitted)}"
    )

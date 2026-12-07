"""番茄钟（behavior/pomodoro.py 和 PetSim 里接它的那一段）。

25 分钟专注 + 5 分钟休息；专注的那一段算安静模式；一个番茄钟结束只说一句；
中途打断没有任何惩罚。时间全部用固定时间戳，基准是 2027-01-13（周三）正午。
"""

from __future__ import annotations

import random
import time

import pytest
from conftest import Clock, Recorder, drive

from deskling.behavior.pomodoro import DEFAULT_BREAK_MIN, DEFAULT_WORK_MIN, PomodoroTimer
from deskling.behavior.signals import OwnerContext
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.story import StoryPlayer, parse_story
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus

SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1
START_LINE = "好，我陪你专注"
WORK_DONE_LINE = "辛苦啦，起来喝口水"
BREAK_DONE_LINE = "休息好了，随时继续"


def at(year, month, day, hour, minute=0, second=0):
    """本地时间的某个时刻。"""
    return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))


NOON = at(2027, 1, 13, 12)  # 周三正午
WORK_SEC = DEFAULT_WORK_MIN * 60
BREAK_SEC = DEFAULT_BREAK_MIN * 60
NO_RANDOM_CALLS = {"behavior": {"random_call_interval": 86400}}  # 和叫声无关的用例把它关远


class Stage(Recorder):
    """接住话和叫声，另外把番茄钟的事件按顺序记下来。"""

    def __init__(self):
        super().__init__()
        self.pomodoro_events = []

    def kinds(self):
        return [e.data["kind"] for e in self.pomodoro_events]


def make_sim(clock, cfg=None, seed=7, **kwargs):
    """一只站在屏幕中间的小家伙，带着舞台（表现层）和事件总线。"""
    stage = Stage()
    bus = EventBus()
    bus.subscribe("pet.pomodoro", stage.pomodoro_events.append)
    sim = PetSim(
        config=config_from_dict(cfg or {}, env={}),
        sink=stage,
        bus=bus,
        rng=random.Random(seed),
        clock=clock,
        **kwargs,
    )
    sim.PAUSE_CHANCE = 0.0  # 不许随机停下：它自己冒出来的闲话不混进来
    sim.place_at(960, FLOOR)
    sim.set_state("idle", duration=WORK_SEC + BREAK_SEC + 600, now=clock())
    return sim, stage, bus


def context(state):
    return OwnerContext(state, "afternoon", False, 0.0)


# ---------------------------------------------------------------- 纯逻辑的计时器
class TestPomodoroTimer:
    def test_default_is_twenty_five_plus_five(self):
        timer = PomodoroTimer()
        assert (DEFAULT_WORK_MIN, DEFAULT_BREAK_MIN) == (25, 5)
        assert timer.work_sec == 1500 and timer.break_sec == 300
        assert not timer.active and not timer.working and not timer.on_break
        assert timer.remaining(NOON) == 0
        assert timer.tick(NOON + 9999) is None, "没在计时时怎么拨都不响"

    def test_durations_can_be_changed(self):
        timer = PomodoroTimer(work_min=50, break_min=10)
        assert (timer.work_sec, timer.break_sec) == (3000, 600)
        timer.set_durations(15, 3)
        assert (timer.work_sec, timer.break_sec) == (900, 180)
        cfg = config_from_dict({"pomodoro": {"work_min": 45, "break_min": 10}}, env={})
        assert (cfg.pomodoro.work_min, cfg.pomodoro.break_min) == (45, 10)

    def test_a_full_cycle(self):
        timer = PomodoroTimer()
        started = timer.start(NOON)
        assert started.kind == "started" and started.line("zh") == START_LINE
        assert timer.working and not timer.on_break
        assert timer.remaining(NOON) == WORK_SEC
        assert timer.remaining(NOON + 100) == WORK_SEC - 100
        assert timer.tick(NOON + WORK_SEC - 1) is None, "差一秒也不算完"
        done = timer.tick(NOON + WORK_SEC)
        assert done.kind == "work_done" and done.line("zh") == WORK_DONE_LINE
        assert timer.on_break and timer.completed_session == 1
        assert timer.remaining(NOON + WORK_SEC) == BREAK_SEC
        assert timer.tick(NOON + WORK_SEC + BREAK_SEC - 1) is None
        rested = timer.tick(NOON + WORK_SEC + BREAK_SEC)
        assert rested.kind == "break_done" and rested.line("zh") == BREAK_DONE_LINE
        assert not timer.active and timer.remaining(NOON + WORK_SEC + BREAK_SEC) == 0

    def test_sessions_keep_counting(self):
        timer = PomodoroTimer()
        timer.start(NOON)
        timer.tick(NOON + WORK_SEC)
        timer.tick(NOON + WORK_SEC + BREAK_SEC)
        timer.start(NOON + 5000)
        assert timer.tick(NOON + 5000 + WORK_SEC).kind == "work_done"
        assert timer.completed_session == 2

    def test_stopping_midway_has_no_penalty(self):
        timer = PomodoroTimer()
        timer.start(NOON)
        stopped = timer.stop()
        assert stopped.kind == "stopped" and stopped.line("zh") == "", "中途停下不嘀咕"
        assert not timer.active and timer.remaining(NOON) == 0
        assert timer.completed_session == 0
        assert timer.tick(NOON + WORK_SEC) is None
        restarted = timer.start(NOON + 10)
        assert restarted.kind == "started", "随时可以重新开始"
        assert timer.remaining(NOON + 10) == WORK_SEC, "时长不被扣"

    def test_events_carry_both_languages(self):
        timer = PomodoroTimer()
        assert timer.start(NOON).line("en") == "Focusing with you"
        assert timer.stop().line("en") == ""
        timer.start(NOON)
        assert timer.tick(NOON + WORK_SEC).line("en") == "Nice work! Grab some water"

    def test_shift_moves_the_remaining_time(self):
        timer = PomodoroTimer()
        timer.start(NOON)
        timer.shift(120)
        assert timer.remaining(NOON) == WORK_SEC + 120
        timer.shift(-600)
        assert timer.remaining(NOON) == WORK_SEC - 480, "拨回去 10 分钟，剩下的跟着少 10 分钟"
        assert timer.tick(NOON + WORK_SEC - 480).kind == "work_done"
        timer.shift(30)
        assert timer.remaining(NOON + WORK_SEC - 480) == BREAK_SEC + 30, "休息那一段也跟着挪"

    def test_shift_does_nothing_when_idle(self):
        timer = PomodoroTimer()
        timer.shift(500)
        assert not timer.active and timer.remaining(NOON) == 0


# ---------------------------------------------------------------- 接到桌宠身上
class TestPomodoroOnThePet:
    def test_starting_says_one_line_and_the_timer_runs(self):
        clock = Clock(NOON)
        sim, stage, _ = make_sim(clock)
        assert sim.start_pomodoro(clock())
        assert stage.said == [START_LINE], f"开始只说一句：期望「{START_LINE}」，实际 {stage.said}"
        assert stage.kinds() == ["started"]
        assert stage.pomodoro_events[-1].data["remaining"] == WORK_SEC
        assert not sim.start_pomodoro(clock()), "已经在计时就不重复开始"
        drive(sim, clock, SCREEN, 100, step=1.0)
        assert sim.pomodoro_left == WORK_SEC - 100, "pomodoro_left 一秒一秒往下数"

    def test_a_finished_session_says_exactly_one_line_and_stretches(self):
        clock = Clock(NOON)
        sim, stage, _ = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.start_pomodoro(clock())
        stage.said.clear()
        drive(sim, clock, SCREEN, WORK_SEC + 2, step=0.5)
        assert clock() >= NOON + WORK_SEC and sim.pomodoro.on_break
        assert stage.said == [WORK_DONE_LINE], (
            f"一个番茄钟结束只说一句：期望只听到「{WORK_DONE_LINE}」，实际 {stage.said}"
        )
        assert sim.overlay == "stretch", (
            f"休息时伸个懒腰：期望画面上是 stretch，实际是 {sim.overlay}"
        )
        drive(sim, clock, SCREEN, 8, step=0.5)
        assert stage.said == [WORK_DONE_LINE], "结束后也不再补别的话"
        assert stage.kinds() == ["started", "work_done"]
        assert stage.pomodoro_events[-1].data["completed"] == 1

    def test_break_end_says_one_line(self):
        clock = Clock(NOON)
        sim, stage, _ = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.start_pomodoro(clock())
        drive(sim, clock, SCREEN, WORK_SEC + BREAK_SEC + 2, step=0.5)
        assert stage.said == [START_LINE, WORK_DONE_LINE, BREAK_DONE_LINE], (
            f"一个番茄钟从头到尾三句：开始、结束、休息完；实际 {stage.said}"
        )
        assert not sim.pomodoro.active and sim.pomodoro_left == 0

    def test_stopping_midway_is_silent_and_costs_nothing(self):
        clock = Clock(NOON)
        sim, stage, _ = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.start_pomodoro(clock())
        drive(sim, clock, SCREEN, 600, step=1.0)
        points, level = sim.bond.points, sim.bond.level
        stage.said.clear()
        assert sim.stop_pomodoro(clock())
        drive(sim, clock, SCREEN, 10, step=0.5)
        assert stage.said == [], f"中途打断不嘀咕：实际说了 {stage.said}"
        assert sim.bond.points == points and sim.bond.level == level, "打断不扣羁绊"
        assert sim.pomodoro_left == 0 and not sim.pomodoro.active
        assert sim.stats.pomodoros() == 0, "没做完的不算数"
        assert stage.kinds() == ["started", "stopped"]
        assert not sim.stop_pomodoro(clock()), "已经停了就没什么可停"

    def test_completed_sessions_are_counted_in_stats(self):
        clock = Clock(NOON)
        sim, stage, _ = make_sim(clock, cfg=NO_RANDOM_CALLS)
        assert sim.stats.pomodoros() == 0
        sim.start_pomodoro(clock())
        drive(sim, clock, SCREEN, WORK_SEC + 1, step=0.5)
        assert sim.stats.pomodoros() == 1, "做完一个番茄钟，当天的数字加一"
        assert sim.progress_dirty, "该存盘了"
        sim.stop_pomodoro(clock())  # 休息到一半停下
        drive(sim, clock, SCREEN, 5, step=0.5)
        assert sim.stats.pomodoros() == 1, "休息那一段不算番茄钟"

    def test_pomodoro_left_counts_down_to_zero(self):
        clock = Clock(NOON)
        sim, _, _ = make_sim(clock)
        sim.start_pomodoro(clock())
        drive(sim, clock, SCREEN, 200, step=1.0)
        assert sim.pomodoro_left == WORK_SEC - 200
        drive(sim, clock, SCREEN, WORK_SEC - 200, step=1.0)
        assert sim.pomodoro_left == BREAK_SEC, "专注结束，开始数休息的倒计时"
        drive(sim, clock, SCREEN, BREAK_SEC, step=1.0)
        assert sim.pomodoro_left == 0, "休息完就归零"

    def test_custom_durations_reach_the_pet(self):
        clock = Clock(NOON)
        sim, stage, _ = make_sim(clock, cfg={"pomodoro": {"work_min": 10, "break_min": 2}})
        sim.start_pomodoro(clock())
        assert sim.pomodoro_left == 600
        drive(sim, clock, SCREEN, 600, step=1.0)
        assert stage.kinds() == ["started", "work_done"], "10 分钟的番茄钟 10 分钟就到"
        assert sim.pomodoro_left == 120

    def test_toggle_starts_and_stops(self):
        clock = Clock(NOON)
        sim, _, _ = make_sim(clock)
        assert sim.toggle_pomodoro(clock()) and sim.pomodoro.active
        assert not sim.toggle_pomodoro(clock()) and not sim.pomodoro.active

    def test_events_on_the_bus(self):
        clock = Clock(NOON)
        sim, _, bus = make_sim(clock, cfg=NO_RANDOM_CALLS)
        every = []
        bus.subscribe_all(every.append)
        sim.start_pomodoro(clock())
        drive(sim, clock, SCREEN, WORK_SEC + BREAK_SEC + 2, step=0.5)
        pomodoro = [e for e in every if e.type == "pet.pomodoro"]
        assert [e.data["kind"] for e in pomodoro] == ["started", "work_done", "break_done"]
        assert pomodoro[1].data["completed"] == 1 and pomodoro[1].data["remaining"] == BREAK_SEC
        assert pomodoro[1].at == NOON + WORK_SEC, "事件盖的是番茄钟结束那一刻"


# ---------------------------------------------------------------- 专注阶段算安静模式
class TestPomodoroQuietPhase:
    def _pet_with_a_story(self, clock):
        story = parse_story(
            {
                "id": "pm",
                "title": "番茄钟",
                "beats": [
                    {
                        "id": "pm_one",
                        "title": "一段",
                        "scene": [{"do": "idle", "say": "轮到我了吗"}],
                    }
                ],
            },
            "zh",
        )
        player = StoryPlayer([story])
        sim, stage, bus = make_sim(clock, story=player)
        return sim, stage, bus, player

    def test_no_new_story_during_the_work_phase(self):
        clock = Clock(NOON)
        sim, stage, _, player = self._pet_with_a_story(clock)
        assert sim.story_due("rest", clock()) is not None, "平时这段剧情是排得上的"
        sim.start_pomodoro(clock())
        assert sim.story_due("rest", clock()) is None, "专注阶段不放新剧情"
        assert not sim.start_scene(player.find("pm_one"), clock()), "专注阶段不开始新剧情"
        said = len(stage.said)
        sim.speak_random("user", clock())
        assert len(stage.said) == said + 1, "你找它说话照常"
        drive(sim, clock, SCREEN, WORK_SEC + 1, step=0.5)
        assert sim.story_due("rest", clock()) is not None, "休息那一段剧情又能排上"

    def test_work_phase_makes_no_random_calls(self):
        """安静模式：不走动、不小憩、不出声。"""
        clock = Clock(NOON)
        sim, stage, _ = make_sim(clock, cfg={"behavior": {"random_call_interval": 0}})
        sim.start_pomodoro(clock())
        drive(sim, clock, SCREEN, 600, step=0.2)
        assert stage.calls == 0, f"番茄钟的专注阶段不该自言自语地叫：10 分钟里叫了 {stage.calls} 声"

    def test_work_phase_stays_quiet_at_bedtime(self):
        clock = Clock(at(2027, 1, 13, 23, 40))  # 周三，过了 23:30 的就寝时间
        sim, stage, _ = make_sim(clock, cfg=NO_RANDOM_CALLS)
        assert sim.policy.is_past_bedtime(clock())
        sim.start_pomodoro(clock())
        stage.said.clear()
        drive(sim, clock, SCREEN, 60, step=0.5)
        assert stage.said == [], f"专注阶段不该插话劝你睡：实际说了 {stage.said}"
        # 对照：没有番茄钟的时候，这时候它是会劝你一句的
        plain_clock = Clock(at(2027, 1, 13, 23, 40))
        plain, plain_stage, _ = make_sim(plain_clock, cfg=NO_RANDOM_CALLS)
        drive(plain, plain_clock, SCREEN, 60, step=0.5)
        assert len(plain_stage.said) == 1, "同一时刻没有番茄钟：一句「早点睡」"

    def test_work_phase_does_not_bring_up_old_memories(self):
        clock = Clock(NOON)
        sim, stage, _ = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.remember("明天要交周报", NOON - 11 * 86400)
        sim.start_pomodoro(clock())
        stage.said.clear()
        drive(sim, clock, SCREEN, 60, step=0.5)
        recalled = [line for line in stage.said if "记得你提过" in line]
        assert recalled == [], f"专注阶段不该提起你说过的事：实际 {recalled}"

    def test_it_stays_put_while_the_timer_runs(self):
        clock = Clock(NOON)
        sim, _, _ = make_sim(clock)
        sim.place_at(1400, FLOOR)
        sim.start_pomodoro(clock())
        drive(sim, clock, SCREEN, 300, step=0.5)
        corner = SCREEN.right - PetSim.FOCUS_CORNER_MARGIN
        assert abs(sim.x - corner) <= 8, f"期望停在右下角（x≈{corner}），实际 x={sim.x}"
        drive(sim, clock, SCREEN, 300, step=0.5)
        assert abs(sim.x - corner) <= 8, "待在下角不走动"

    def test_pomodoro_and_focus_mode_work_together(self):
        clock = Clock(NOON)
        sim, _, _, _ = self._pet_with_a_story(clock)
        sim.start_pomodoro(clock())
        sim.apply_context(context("focusing"), clock())
        assert sim.focus_mode and sim.story_due("rest", clock()) is None
        sim.apply_context(context("active"), clock())
        assert not sim.focus_mode, "你停下了：专注模式退出"
        assert sim.story_due("rest", clock()) is None, "番茄钟还在计时：照样安静"
        drive(sim, clock, SCREEN, WORK_SEC + 1, step=0.5)
        assert sim.story_due("rest", clock()) is not None, "番茄钟结束了：恢复平常"

    def test_timer_lines_are_spoken_in_quiet_hours_and_focus(self):
        clock = Clock(NOON)
        sim, stage, _ = make_sim(
            clock, cfg={"behavior": {"quiet_hours_start": "00:00", "quiet_hours_end": "23:59"}}
        )
        sim.apply_context(context("focusing"), clock())
        assert sim.focus_mode
        sim.start_pomodoro(clock())
        assert stage.said == [START_LINE], "你自己定的闹钟，免打扰、专注里也提醒"
        drive(sim, clock, SCREEN, WORK_SEC + 2, step=0.5)
        assert stage.said == [START_LINE, WORK_DONE_LINE], f"到点那一句照说：实际 {stage.said}"


@pytest.mark.parametrize("line", [START_LINE, WORK_DONE_LINE, BREAK_DONE_LINE])
def test_pomodoro_lines_fit_the_bubble(line):
    assert len(line) <= 14, f"「{line}」超过 14 个字"

"""剧情场景播放器 v0 + 第 1 章「安家」：触发条件、跳过不再放、回看、红线检查。"""

from __future__ import annotations

import random

from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.story import StoryPlayer, load_stories
from deskling.core.events import EventBus


class _Clock:
    def __init__(self, t: float = 1_796_428_800.0) -> None:  # 2026-12-05
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> float:
        self.t += dt
        return self.t


class _Sink:
    def __init__(self) -> None:
        self.said = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def call(self) -> None:
        pass


def test_ch1_loads_and_respects_10_lines_and_14_char_limit():
    stories = load_stories(lang="zh")
    assert stories
    ch1 = next(s for s in stories if s.id == "ch1")
    assert len(ch1.beats) == 3
    total_lines = 0
    for beat in ch1.beats:
        for step in beat.steps:
            if step.say:
                total_lines += 1
                assert len(step.say) <= 14, step.say
    assert total_lines <= 10


def test_story_plays_skips_and_replays():
    stories = load_stories(lang="zh")
    player = StoryPlayer(stories)
    clk = _Clock()
    sink = _Sink()
    bus = EventBus()
    sim = PetSim(sink=sink, bus=bus, rng=random.Random(1), clock=clk, story=player)
    sim.adopted_at = "2026-12-04T10:00:00"
    bounds = Bounds(0, 800, 600)

    # 陪伴未满 1 小时：不触发
    assert sim.story_due("rest", clk()) is None

    # 陪伴满 1 小时：触发第 1 段
    sim.stats.record_accompany(3600.0, clk(), active=True)
    beat = sim.story_due("rest", clk())
    assert beat is not None and beat.id == "ch1_first_hour"
    assert sim.start_scene(beat, clk())
    assert sim.in_scene
    assert sink.said

    # 中途摸一下跳过：记为看过，不再触发
    sim.interrupt(clk.advance(0.5))
    assert not sim.in_scene
    assert "ch1_first_hour" in player.seen
    assert sim.story_due("rest", clk()) is not beat

    # 可以回看
    assert sim.replay_story("ch1_first_hour", clk())
    assert sim.in_scene
    for _ in range(200):
        clk.advance(0.1)
        sim.step(clk(), bounds)
        if not sim.in_scene:
            break
    assert not sim.in_scene

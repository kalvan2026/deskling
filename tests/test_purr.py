"""长按摸头打呼噜：状态切换、呼噜声合成、不触发台词、松手 1 秒内停下。"""

from __future__ import annotations

import random

from deskling.audio import synth
from deskling.audio.player import SoundPlayer
from deskling.behavior.sim import Bounds, PetSim
from deskling.core.events import EventBus
from deskling.layout import BUBBLE_AREA


class _Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> float:
        self.t += dt
        return self.t


class _RecorderSink:
    def __init__(self) -> None:
        self.said = []
        self.calls = 0
        self.purrs = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def call(self) -> None:
        self.calls += 1

    def purr(self, intensity: float) -> None:
        self.purrs.append(intensity)


def test_purr_enters_state_without_speaking_and_stops_within_1s():
    clk = _Clock()
    sink = _RecorderSink()
    bus = EventBus()
    events = []
    bus.subscribe_all(lambda e: events.append(e.type))
    sim = PetSim(sink=sink, bus=bus, rng=random.Random(1), clock=clk)
    bounds = Bounds(0, 800, 600)

    # 点在气泡区不触发
    assert not sim.start_purr(50, BUBBLE_AREA - 5, now=clk())
    assert sim.state != "purr"

    # 长按进入 purr，不触发摸头台词
    assert sim.start_purr(60, BUBBLE_AREA + 20, now=clk())
    assert sim.state == "purr"
    assert sink.said == []

    # 持续按住期间：冒爱心、发出呼噜声、不说话
    for _ in range(10):
        clk.advance(0.1)
        sim.step(clk(), bounds)
    assert len(sim.hearts) > 0
    assert len(sink.purrs) > 0
    assert sink.said == []

    # 松手后 1 秒内停下回到 idle
    sim.stop_purr(now=clk())
    for _ in range(9):
        clk.advance(0.1)
        sim.step(clk(), bounds)
    assert sim.state == "idle"
    assert "pet.purr_started" in events
    assert "pet.purr_stopped" in events


def test_purr_streak_increases_intensity():
    clk = _Clock()
    sim = PetSim(sink=_RecorderSink(), rng=random.Random(2), clock=clk)
    sim.start_purr(60, BUBBLE_AREA + 20, now=clk())
    i1 = sim.purr_intensity
    sim.stop_purr(now=clk.advance(0.5))
    clk.advance(1.0)
    sim.start_purr(60, BUBBLE_AREA + 20, now=clk())
    i2 = sim.purr_intensity
    assert i2 > i1


def test_purr_synth_and_player(tmp_path):
    assert synth.has_recipe("purr")
    assert synth.has_recipe("purr_mid")
    assert synth.has_recipe("purr_loud")

    played = []
    stopped = []
    t = [10.0]
    player = SoundPlayer(
        cache_dir=tmp_path / "cache",
        clock=lambda: t[0],
        play=lambda p: (played.append(("play", p.name)), True)[1],
        loop=lambda p: (played.append(("loop", p.name)), True)[1],
        stop=lambda: stopped.append(1),
    )
    assert player.purr(0.4)
    assert player.purr(0.4)  # 同一档不重复重起
    assert len(played) == 1
    assert player.purr(0.9)  # 升档重新起
    assert played[0][1].startswith("purr-v")
    assert played[1][1].startswith("purr_loud-v")
    assert not player.purr(0.0)
    assert stopped

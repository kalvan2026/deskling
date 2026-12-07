"""出场与谢幕：走进来、走出去，不超过 2 秒，二次退出立刻结束。"""

from __future__ import annotations

import random

from deskling.behavior.sim import Bounds, PetSim
from deskling.core.events import EventBus


class _Clock:
    def __init__(self, t: float = 1000.0) -> None:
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


def test_entrance_finishes_within_2_seconds():
    clk = _Clock()
    sink = _Sink()
    bus = EventBus()
    events = []
    bus.subscribe_all(lambda e: events.append(e.type))
    sim = PetSim(sink=sink, bus=bus, rng=random.Random(1), clock=clk)
    bounds = Bounds(0, 800, 600)

    sim.begin_entrance(bounds, now=clk())
    assert sim.state == "walk"
    assert sink.said  # 边走边打招呼

    start = clk()
    for _ in range(30):
        clk.advance(0.07)
        sim.step(clk(), bounds)
        if sim.state == "idle":
            break
    assert sim.state == "idle"
    assert clk() - start <= 2.0
    assert "pet.entered" in events


def test_exit_finishes_within_2_seconds_and_double_quit_immediate():
    clk = _Clock()
    sink = _Sink()
    sim = PetSim(sink=sink, rng=random.Random(2), clock=clk)
    bounds = Bounds(0, 800, 600)
    sim.place_at(400, 600)

    done = []
    assert sim.begin_exit(bounds, on_done=lambda: done.append("done"), now=clk())
    assert sim.is_exiting

    start = clk()
    for _ in range(35):
        clk.advance(0.07)
        sim.step(clk(), bounds)
        if done:
            break
    assert done == ["done"]
    assert clk() - start <= 2.0
    assert sink.said  # 走到边缘回头道别

    # 二次点击退出立刻结束
    done2 = []
    sim.begin_exit(bounds, on_done=lambda: done2.append("first"), now=clk())
    assert not sim.begin_exit(bounds, on_done=lambda: done2.append("immediate"), now=clk())
    assert done2 == ["immediate"]

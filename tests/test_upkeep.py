"""低频维护（``Upkeep``）：每 20 秒一轮的日常检查，和它什么时候什么都不做。

- 启动后的第一拍只记时间：这会儿它还在从屏幕边上往里走，剧情、节日话、心意卡都等它站定
- 主人连续工作着的时候，心意卡不递、剧情不开讲；停下来才来
- 进度有变化才落盘，最多一分钟一次
"""

import random
import time

from conftest import Clock

from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.signals import STATE_FOCUSING, OwnerSignals
from deskling.behavior.sim import PetSim
from deskling.core.events import EventBus
from deskling.ui.upkeep import Upkeep


def _at(month, day, hour=10, minute=0) -> float:
    return time.mktime((2027, month, day, hour, minute, 0, 0, 0, -1))


def _sim(clk, **parts) -> PetSim:
    return PetSim("cat", "f", True, rng=random.Random(5), clock=clk, bus=EventBus(), **parts)


def _count_rounds(monkeypatch, upkeep) -> list:
    """记下每一轮日常检查是什么时候跑的（照常跑，只是多记一笔）。"""
    rounds = []
    run = upkeep._housekeeping

    def note(now):
        rounds.append(now)
        run(now)

    monkeypatch.setattr(upkeep, "_housekeeping", note)
    return rounds


def test_the_first_beat_only_notes_the_time_and_then_it_is_once_every_twenty_seconds(monkeypatch):
    clk = Clock(_at(2, 6))
    sim = _sim(clk, festivals=FestivalEngine())
    upkeep = Upkeep(sim, None, festivals=sim.festivals)
    rounds = _count_rounds(monkeypatch, upkeep)

    upkeep.tick(clk())
    assert rounds == [], "启动后的第一拍：它还在往里走、招呼没说完，什么都先不做"
    for _ in range(19):
        clk.advance(1.0)
        upkeep.tick(clk())
    assert rounds == []
    clk.advance(1.0)
    upkeep.tick(clk())
    assert len(rounds) == 1, "站定了二十秒，第一轮才来"
    for _ in range(19):
        clk.advance(1.0)
        upkeep.tick(clk())
    assert len(rounds) == 1, "之后每二十秒一轮，不多不少"
    upkeep.tick(clk() + 1.0)
    assert len(rounds) == 2


def test_while_you_keep_working_no_note_and_no_story_is_pushed_your_way(monkeypatch):
    clk = Clock(_at(2, 14))
    idle = [1.0]  # 键鼠刚动过：你一直在敲字
    signals = OwnerSignals()
    sim = _sim(clk)
    notes, asked = [], []
    monkeypatch.setattr(sim, "story_due", lambda moment, now=None: asked.append(moment))
    upkeep = Upkeep(
        sim,
        None,
        signals=signals,
        idle_fn=lambda: idle[0],
        on_note_card=lambda now: notes.append(now),
    )
    rounds = _count_rounds(monkeypatch, upkeep)

    for _ in range(45):  # 四十五秒里你一直没停手；当中过了两轮日常检查
        clk.advance(1.0)
        upkeep.tick(clk())
    assert signals.context.state == STATE_FOCUSING and len(rounds) == 2
    assert notes == [] and asked == [], "你正忙着：心意卡先不递，剧情也先不开讲"

    start = clk()
    idle[0] = 60.0  # 你停下来歇了口气
    for _ in range(30):  # 手停了半分钟：最近这一分钟里大半还是你在忙，它先当没看见
        clk.advance(1.0)
        upkeep.tick(clk())
    assert notes == [] and asked == [], "刚停下那会儿还不算：歇一口气的工夫不算歇下"
    for _ in range(10):
        clk.advance(1.0)
        upkeep.tick(clk())
    assert signals.context.state != STATE_FOCUSING
    assert len(notes) == 1 and notes[0] > start + 30 and asked == ["rest"], "缓过来了才递上来"


def test_progress_is_written_only_when_there_is_something_new_and_at_most_once_a_minute():
    clk = Clock(_at(3, 3))
    sim = _sim(clk)
    writes = []
    upkeep = Upkeep(sim, None, persist=lambda: writes.append(clk()))
    start = clk()

    upkeep.tick(start)
    upkeep.tick(start + 30)
    assert writes == [], "没有新东西不写"

    sim.progress_dirty = True
    upkeep.tick(start + 40)
    assert len(writes) == 1 and not sim.progress_dirty, "有了新东西：这是头一回，马上写"

    sim.progress_dirty = True
    upkeep.tick(start + 61)
    upkeep.tick(start + 99)
    assert len(writes) == 1, "之后最多一分钟写一次"
    upkeep.tick(start + 100)
    assert len(writes) == 2


def test_the_systems_reduce_motion_switch_is_asked_about_once_a_round():
    clk = Clock(_at(3, 3))
    sim = _sim(clk)
    upkeep = Upkeep(sim, None)  # 没接这一路的应用：什么都不问
    upkeep.tick(clk())
    clk.advance(Upkeep.INTERVAL)
    upkeep.tick(clk())

    asked = []
    upkeep = Upkeep(sim, None, on_motion_pref=lambda: asked.append(clk()))
    upkeep.tick(clk())
    assert asked == [], "启动后的第一拍不问：开关是什么，装配的时候已经问过了"
    for _ in range(int(Upkeep.INTERVAL) - 1):
        clk.advance(1.0)
        upkeep.tick(clk())
    assert asked == []
    clk.advance(1.0)
    upkeep.tick(clk())
    assert len(asked) == 1, "每二十秒问一遍：主人在系统设置里改过，不用重启就跟上"


def test_what_the_integrations_handed_over_lands_first_on_every_beat(monkeypatch):
    """集成递来的东西在每一拍的最前面落地：这一拍里桌宠问「外面现在怎么样」，拿到的是最新的一手。"""
    clk = Clock(_at(3, 3))
    sim = _sim(clk)
    order = []
    signals = OwnerSignals()
    update = signals.update

    def note_update(now, idle):
        order.append("signal")
        return update(now, idle)

    monkeypatch.setattr(signals, "update", note_update)
    # 只有这条测试自己置的「有新东西要存」才算数：看一眼你这一步不改进度
    monkeypatch.setattr(sim, "apply_context", lambda ctx, now: None)
    upkeep = Upkeep(
        sim,
        None,
        signals=signals,
        idle_fn=lambda: 0.0,
        persist=lambda: order.append("persist"),
        pump=lambda now: order.append(("pump", now)),
    )
    monkeypatch.setattr(upkeep, "_housekeeping", lambda now: order.append("round"))
    start = clk()
    sim.progress_dirty = True

    upkeep.tick(start)  # 第一拍：有新东西就存，别的先不做，拍子照走
    assert order == [("pump", start), "signal", "persist"]
    upkeep.tick(start + 20)
    assert order[3:] == [("pump", start + 20), "signal", "round"], (
        "到了一轮的时候：拍子仍然在最前面"
    )
    upkeep.tick(start + 61)  # 离上一回存了一分多钟，可是没有新东西：不存
    assert order[-3:] == [("pump", start + 61), "signal", "round"]
    sim.progress_dirty = True
    upkeep.tick(start + 70)  # 有新东西：这一拍就存；还没到一轮，不做日常检查
    assert order[-3:] == [("pump", start + 70), "signal", "persist"]
    upkeep.tick(start + 81)
    assert order[-3:] == [("pump", start + 81), "signal", "round"]

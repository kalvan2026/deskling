"""它叼东西回来给你：落到行为层是什么样。

只在你也在、它正发着呆的时候；头一件来得早一些，一天最多一件，没叼过的优先，都齐了
就不再叼。状态机一点不动（只是画面上盖一个姿势、多说一句话），主随机流一个数都不抽——
所以默认配置下的行为轨迹和没有这个功能时一模一样。"""

from __future__ import annotations

import random
import time

import pytest

from deskling.behavior.collection import ITEMS
from deskling.behavior.lines import shared_lines
from deskling.behavior.respond import KIND_REACT
from deskling.behavior.sim import Bounds, PetSim, _Follow
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.state import PetState

BOUNDS = Bounds(0, 1919, 1079)
NO_NAPS = {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}  # 不打盹、不自己睡
A_DAY = 86400.0


def _at(month, day, hour=10, year=2027) -> float:
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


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


class Counting:
    """包住主随机流，数它被抽了几次。"""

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


def make(now: float = None, rng=None, **kwargs):
    clk = Clock(now if now is not None else _at(3, 3))
    stage = Stage()
    bus = EventBus()
    sim = PetSim(
        sink=stage,
        bus=bus,
        rng=rng if rng is not None else random.Random(11),
        clock=clk,
        config=config_from_dict(NO_NAPS, env={}),
        **kwargs,
    )
    sim.FETCH_QUIET_SEC = 0.0  # 「刚说过话先不叼」单独有一个用例看
    return sim, clk, stage, bus


def run(sim, clk, seconds: float, idle: float = 5.0) -> None:
    """主循环照常跑 ``seconds`` 秒（主人在电脑前）。"""
    for _ in range(int(round(seconds / 0.07))):
        clk.advance(0.07)
        sim.step(clk(), BOUNDS, idle)


def eager(sim) -> None:
    """让它每次看的时候一定叼（概率和热身都不管），只留「发着呆、你在」这两个条件。"""
    sim.FETCH_WARMUP_SEC = 0.0
    sim.FETCH_PROBE_SEC = 0.0
    sim.FETCH_CHANCE = 1.0


def found_items(bus) -> list:
    out = []
    bus.subscribe("pet.item_found", lambda event: out.append(dict(event.data)))
    return out


# ---------------------------------------------------------------- 什么时候叼
def test_it_brings_something_back_while_it_is_idling_and_you_are_there():
    sim, clk, stage, bus = make()
    found = found_items(bus)
    eager(sim)
    sim.set_state("idle", duration=600.0)
    run(sim, clk, 2.0)
    assert len(found) == 1, "你也在、它正发着呆：叼回来一件"
    assert sim.collection.count == 1
    item = next(iter(sim.collection.items))
    assert found[0]["item"] == item and found[0]["emoji"] and found[0]["label"]
    assert sim.overlay == "fetch", "叼着东西给你看一会儿"
    assert stage.said[-1] in shared_lines("zh").found
    assert sim.progress_dirty, "收藏要落盘"
    run(sim, clk, 5.0)
    assert sim.overlay != "fetch", "看完了就回到平时的样子"


@pytest.mark.parametrize(
    "busy",
    [
        "walking",
        "coming",
        "away",
        "focus",
        "sleeping",
        "dancing",
        "held",
    ],
)
def test_it_only_does_so_when_it_is_idling_and_you_are_there(busy):
    sim, clk, stage, bus = make()
    found = found_items(bus)
    eager(sim)
    sim.PAUSE_CHANCE = 0.0  # 散步途中不停下来发呆
    sim.set_state("idle", duration=600.0)
    idle = 5.0
    if busy == "walking":
        sim.set_state("walk")
    elif busy == "coming":
        sim.come_x = 500
        sim.set_state("walk")
    elif busy == "away":
        idle = 900.0  # 键鼠闲了很久：你不在电脑前
    elif busy == "focus":
        sim.set_focus_manual(True)
    elif busy == "sleeping":
        sim.set_state("sleep", kind="manual")
    elif busy == "dancing":
        sim.set_state("dance")
    elif busy == "held":
        sim.pick_up()
    run(sim, clk, 3.0, idle)
    assert found == [] and sim.collection.count == 0, busy


def test_the_first_minutes_after_it_shows_up_it_just_walks_in():
    sim, clk, stage, bus = make()
    found = found_items(bus)
    sim.FETCH_PROBE_SEC = 0.0
    sim.FETCH_CHANCE = 1.0  # 概率拉满，只看热身
    sim.set_state("idle", duration=600.0)
    run(sim, clk, 30.0)
    assert found == [], "刚露面先不叼"
    clk.now += sim.FETCH_WARMUP_SEC + 1.0
    run(sim, clk, 1.0)
    assert len(found) == 1


def test_the_very_first_one_comes_sooner_than_the_ones_after_it():
    # 同一个随机数，落在「平时的概率」和「头一件的概率」之间
    seed = next(s for s in range(500) if 0.05 <= random.Random(s).random() < 0.05 * 1.5)
    sim, clk, stage, bus = make()
    found = found_items(bus)
    sim.FETCH_WARMUP_SEC, sim.FETCH_PROBE_SEC = 0.0, 0.0
    sim._frng = random.Random(seed)
    sim.collection.add("bug", clk() - A_DAY)  # 昨天叼过一件，今天还能再叼
    sim.set_state("idle", duration=600.0)
    run(sim, clk, 2.0)
    assert found == [], "已经有一件了：这个数不够大，不叼"
    sim._frng = random.Random(seed)  # 同样的运气，换给还没叼过东西的它
    sim.collection.items.clear()
    sim._fetch_probe = 0.0
    run(sim, clk, 2.0)
    assert len(found) == 1 and found[0]["item"] != "bug", "头一件容易一些"


def test_a_lively_one_does_it_more_often():
    seed = next(s for s in range(500) if 0.05 <= random.Random(s).random() < 0.05 * 1.5)
    sim, clk, stage, bus = make(personality={"lively": 0.2})
    found = found_items(bus)
    sim.FETCH_WARMUP_SEC, sim.FETCH_PROBE_SEC = 0.0, 0.0
    sim._frng = random.Random(seed)
    sim.collection.add("bug", clk() - A_DAY)  # 昨天叼过一件，今天还能再叼
    sim.set_state("idle", duration=600.0)
    run(sim, clk, 2.0)
    assert len(found) == 1, "活泼的它：平时不敢保证的事，它更愿意做"


def test_a_full_collection_means_no_more_fetching():
    sim, clk, stage, bus = make()
    found = found_items(bus)
    eager(sim)
    sim.collection.items.update({item.id: "2027-01-01T10:00:00" for item in ITEMS})
    sim.set_state("idle", duration=600.0)
    run(sim, clk, 5.0)
    assert found == []


# ---------------------------------------------------------------- 不抢话
def test_it_does_not_fetch_right_after_saying_something():
    sim, clk, stage, bus = make()
    found = found_items(bus)
    eager(sim)
    sim.FETCH_QUIET_SEC = 30.0
    sim.set_state("idle", duration=600.0)
    sim._say("刚才打了个小盹", KIND_REACT, clk())  # 你刚回来，它补了一句
    run(sim, clk, 25.0)
    assert found == [], "那句话还没落定，先不叼东西"
    run(sim, clk, 8.0)
    assert len(found) == 1, "安静了一会儿才叼"


def test_a_line_still_waiting_to_be_said_comes_first():
    sim, clk, stage, bus = make()
    found = found_items(bus)
    eager(sim)
    sim.set_state("idle", duration=600.0)
    sim._followups.append(_Follow(clk() + 3600.0, "return_nap", "react", {}, True))
    run(sim, clk, 3.0)
    assert found == [], "还有一句等着说（比如你不在的时候的那句）：先说那句"
    sim._followups.clear()
    run(sim, clk, 2.0)
    assert len(found) == 1


# ---------------------------------------------------------------- 不动行为，不动主随机流
def test_fetching_neither_moves_it_nor_touches_the_main_random_stream():
    quiet_rng, busy_rng = Counting(7), Counting(7)
    calm, clk_a, stage_a, _bus = make(rng=quiet_rng)
    busy, clk_b, stage_b, _bus = make(rng=busy_rng)
    for sim in (calm, busy):
        sim.PAUSE_CHANCE = 0.0
        sim.FETCH_WARMUP_SEC = 0.0
        sim.FETCH_PROBE_SEC = 0.0
        sim.set_state("idle", duration=600.0)
    calm.FETCH_CHANCE = 0.0  # 从不叼
    busy.FETCH_CHANCE = 1.0  # 一定叼
    path_a, path_b = [], []
    for _ in range(200):  # 十四秒
        for sim, clk, path in ((calm, clk_a, path_a), (busy, clk_b, path_b)):
            clk.advance(0.07)
            sim.step(clk(), BOUNDS, 5.0)
            path.append((sim.state, sim.x, sim.y, sim.dir, sim.flip, sim.frame_i, sim.state_until))
    assert busy.collection.count == 1 and calm.collection.count == 0
    assert path_a == path_b, "状态、位置、朝向、帧号、发呆到什么时候都一样"
    assert quiet_rng.calls == busy_rng.calls, "主随机流抽的次数一样"
    assert stage_a.said == [] and len(stage_b.said) == 1, "只多了一句「捡到一个」"


# ---------------------------------------------------------------- 存档
def test_the_collection_and_personality_survive_the_save_file(tmp_path):
    from deskling.state import StateStore

    store = StateStore(tmp_path / "pet.json", clock=Clock(_at(3, 3)))
    state = PetState(
        collection={"items": {"bug": "2027-03-03T10:00:00", "nope": "x"}},
        personality={"day": "2027-03-03", "lively": 0.12, "bogus": 9},
    )
    assert store.save(state)
    loaded = store.load()
    assert loaded.collection == {"items": {"bug": "2027-03-03T10:00:00", "nope": "x"}}
    assert loaded.personality == {"day": "2027-03-03", "lively": 0.12, "bogus": 9}
    sim, clk, stage, bus = make(collection=loaded.collection, personality=loaded.personality)
    assert sim.collection.has("bug") and sim.collection.count == 1
    assert sim.personality.day == "2027-03-03" and sim.personality.value("lively") == 0.12


def test_a_save_file_without_those_sections_is_still_fine():
    assert PetState().personality == {} and PetState().collection == {}
    assert "personality" not in PetState().to_dict() and "collection" not in PetState().to_dict()
    sim, clk, stage, bus = make(personality=None, collection=None)
    assert sim.personality.traits() == () and sim.collection.count == 0

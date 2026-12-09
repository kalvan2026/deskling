"""主人状态感知 v1：只用空闲秒数识别四种状态，隐私红线（不导入窗口/按键模块）。"""

from __future__ import annotations

import ast
import time
from pathlib import Path

from deskling.behavior.signals import (
    STATE_ACTIVE,
    STATE_AWAY,
    STATE_FOCUSING,
    STATE_UNKNOWN,
    OwnerSignals,
)


def _mktime(year: int, month: int, day: int, hour: int, minute: int = 0) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


def test_signals_detects_four_states():
    sig = OwnerSignals(away_sec=300.0)
    t = _mktime(2026, 12, 8, 14, 0)

    # 1. 刚启动，少量在场样本 → active
    ctx = sig.update(t, 1.0)
    assert ctx is not None and ctx.state == STATE_ACTIVE and ctx.slot == "afternoon"

    # 2. 连续输入超过 10 秒 → focusing
    got_focus = False
    for i in range(1, 15):
        c = sig.update(t + i, 0.5)
        if c is not None and c.state == STATE_FOCUSING:
            got_focus = True
    assert got_focus

    # 3. 长时间离开 → away
    c_away = sig.update(t + 20, 350.0)
    assert c_away is not None and c_away.state == STATE_AWAY

    # 4. 深夜识别
    t_night = _mktime(2026, 12, 8, 23, 30)
    c_night = sig.update(t_night, 1.0)
    assert c_night is not None and c_night.late_night is True and c_night.slot == "late_night"

    # 5. 连续精确 0.0 超过 12 秒 → unknown（系统读不到空闲）
    sig2 = OwnerSignals()
    got_unknown = False
    for i in range(15):
        c = sig2.update(t + i, 0.0)
        if c is not None and c.state == STATE_UNKNOWN:
            got_unknown = True
    assert got_unknown


def test_signals_privacy_imports_only_pure_modules():
    """隐私红线：signals.py 不能导入任何读取按键、窗口或网络的模块。"""
    src = Path("src/deskling/behavior/signals.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    allowed = {
        "__future__",
        "time",
        "collections",
        "dataclasses",
        "typing",
        "deskling.behavior.lines",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name in allowed, alias.name
        elif isinstance(node, ast.ImportFrom):
            assert node.module in allowed, node.module


# ---------------------------------------------------------------- 外面的事实
def test_world_facts_are_kept_as_small_plain_data():
    from deskling.behavior.signals import FACT_ITEMS_MAX, FACT_NAME_MAX, WorldSignals

    world = WorldSignals()
    fact = world.set("music.playing", "yes", source="music", now=10.0)
    assert (fact.name, fact.value, fact.source, fact.at, fact.until) == (
        "music.playing",
        "yes",
        "music",
        10.0,
        None,
    )
    # 文字截到 200；整数夹住；不是数的浮点、无穷大、对象、字节，一律当「没有」
    assert world.set("t", "字" * 300, source="a", now=0).value == "字" * 200
    assert world.set("big", 2**60, source="a", now=0).value == 2**53
    assert world.set("f", 1.5, source="a", now=0).value == 1.5
    for nothing in (float("nan"), float("inf"), -float("inf"), object(), b"bytes", lambda: 1):
        assert world.set("gone", nothing, source="a", now=0) is None
        assert world.get("gone", 0) is None
    # 一层的列表和字典留得下（最多 16 项）；更深的一层摊成「没有」；空的是「没有」
    assert world.set("list", ["a", 1, True, None, {"x": 1}], source="a", now=0).value == (
        "a",
        1,
        True,
        None,
    )
    assert world.set("dict", {"a": 1, "b": [1], "c": "x"}, source="a", now=0).value == {
        "a": 1,
        "c": "x",
    }
    assert world.set("many", list(range(40)), source="a", now=0).value == tuple(
        range(FACT_ITEMS_MAX)
    )
    assert world.set("empty", [], source="a", now=0) is None
    assert world.set("empty", {}, source="a", now=0) is None
    assert world.set("n" * 80, 1, source="a", now=0).name == "n" * FACT_NAME_MAX
    assert world.set(" padded ", 1, source="a", now=0).name == "padded"
    assert world.set("s", 1, source=None, now=0).source == ""


def test_world_facts_expire_and_are_taken_back_by_whose_they_are():
    from deskling.behavior.signals import WorldSignals

    world = WorldSignals()
    world.set("weather.sky", "rain", source="weather", now=100.0, ttl=10)
    world.set("weather.city", "杭州", source="weather", now=100.0)
    world.set("music.playing", "yes", source="music", now=100.0, ttl=10)
    assert world.get("weather.sky", 109.9) == "rain"
    assert world.get("weather.sky", 110.0) is None  # 到点就散
    assert world.get("weather.city", 110.0) == "杭州"  # 没写期限的一直留着，等放的人来撤
    assert world.names(110.0) == ("weather.city",)
    assert world.alive("music.playing", 105.0) and not world.alive("music.playing", 111.0)
    # 带 ttl 的每一回都算续命
    assert world.set("music.playing", "yes", source="music", now=105.0, ttl=10) is not None
    assert world.get("music.playing", 114.9) == "yes"
    assert world.prune(111.0) == ("weather.sky",)
    assert world.prune(111.0) == ()
    assert world.snapshot(111.0) == {"music.playing": "yes", "weather.city": "杭州"}
    # 值没变、又没期限的：不动
    assert world.set("weather.city", "杭州", source="weather", now=112.0) is None
    # 撤：写了来源，就只撤那个来源放的
    assert world.clear("weather.city", source="music") is None
    assert world.clear("weather.city", source="weather").value == "杭州"
    assert world.clear("weather.city") is None
    # 一个来源放的全收走：它停了、出错了、权限没了的时候
    world.set("weather.sky", "cloudy", source="weather", now=112.0)
    world.set("other", 1, source="music", now=112.0)
    assert world.drop("weather") == ("weather.sky",)
    assert world.drop("nobody") == ()
    assert set(world.snapshot(112.0)) == {"music.playing", "other"}
    world.clear_all()
    assert world.snapshot(112.0) == {} and world.names(112.0) == ()


def test_world_facts_with_no_name_no_value_or_a_bad_deadline_are_nothing():
    from deskling.behavior.signals import WorldSignals

    world = WorldSignals()
    for name in ("", "   ", None, 3):
        assert world.set(name, 1, source="a", now=0) is None
    assert world.set("x", None, source="a", now=0) is None
    assert world.set("x", 1, source="a", now=0).value == 1
    assert world.set("x", None, source="a", now=0) is None  # 放了个「没有」等于撤掉
    assert world.get("x", 0) is None
    # 期限写得不像数、是负的、是零：等于撤掉
    for ttl in ("soon", "abc", -1, 0, [1]):
        assert world.set("y", 1, source="a", now=5.0, ttl=ttl) is None, ttl
    assert world.set("y", 1, source="a", now=5.0, ttl=0.5).until == 5.5


def test_the_pet_asks_the_world_but_the_world_is_never_part_of_the_pet():
    """桌宠只管问一句「外面现在怎么样」。外面的事实住在 WorldSignals 里，不是存档的一部分。"""
    import random

    from conftest import Clock

    from deskling.behavior.signals import WorldSignals
    from deskling.behavior.sim import PetSim
    from deskling.core.events import EventBus

    world = WorldSignals()
    world.set("music.playing", "yes", source="music", now=1.0)
    sim = PetSim("cat", "f", True, rng=random.Random(5), clock=Clock(), bus=EventBus(), world=world)
    assert sim.world is world and sim.world.get("music.playing", 1.0) == "yes"
    # 不传、传错了：也给一个空的，用的人不用判空
    for junk in (None, "music", object()):
        plain = PetSim(
            "cat", "f", True, rng=random.Random(5), clock=Clock(), bus=EventBus(), world=junk
        )
        assert isinstance(plain.world, WorldSignals) and plain.world.snapshot() == {}

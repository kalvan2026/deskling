"""集成框架：权限是封闭的几张、宿主守的几条（你不开它不起、出事只到它自己为止、递来的东西
只在界面线程上落地）、集成的声明写错了在定义类的时候就露馅。

这里都是真的线程：每条集成在自己的线程里跑，测试这边一边等一边替界面线程「拍」。
"""

import logging
import sys
import threading
import time
import types

import pytest
from conftest import ROOT, Clock

from deskling import plugins
from deskling.behavior.signals import WorldSignals
from deskling.core import i18n
from deskling.core.events import EventBus
from deskling.plugins import base as plugin_base
from deskling.plugins import builtin as builtin_module
from deskling.plugins import host as plugin_host
from deskling.plugins.base import (
    ACTIVE,
    CHOICE,
    DENIED,
    FAILED,
    FORBIDDEN,
    LINES,
    OFF,
    PATH,
    PERM_FILES,
    PERM_LOCATION,
    PERM_NETWORK,
    PERM_SYSTEM,
    PERMISSIONS,
    PICK_FILE,
    PICK_FOLDER,
    SETUP,
    STARTING,
    TEXT,
    UNAVAILABLE,
    Integration,
    Setting,
    Status,
    problems_of,
)
from deskling.plugins.host import PluginHost

ALL = ["boom_poll", "boom_start", "no_construct", "ticker"]


@pytest.fixture(autouse=True)
def quick_polls(monkeypatch):
    """看外面的间隔，下限放到 10 毫秒：这些测试要的是「来回几遍」，不是真等一秒。"""
    monkeypatch.setattr(PluginHost, "MIN_POLL_SEC", 0.01)


def _await(predicate, timeout=5.0):
    """只等，不拍。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


def _settle(predicate, host, timeout=5.0):
    """等着事情发生：一边等一边替界面线程拍（宿主的 pump）。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        host.pump()
        if predicate():
            return True
        time.sleep(0.005)
    host.pump()
    return bool(predicate())


def _unit(host, plugin_id):
    return host._units.get(plugin_id)


def _of(host, cls):
    """那条集成此刻的实例（要等它的线程把它构造好、start 跑过）。"""

    def ready():
        unit = _unit(host, cls.id)
        it = getattr(unit, "integration", None)
        return isinstance(it, cls) and hasattr(it, "started")

    assert _settle(ready, host), f"{cls.id} 没起来"
    return _unit(host, cls.id).integration


# ---------------------------------------------------------------- 测试用的集成
class Ticker(Integration):
    """好好跑着的那一个：每一回看一眼外面，都说天是晴的。"""

    id = "ticker"
    permissions = (PERM_SYSTEM,)
    poll_interval = 0.02

    def start(self, now):
        self.started = True
        self.seen = 0
        self.thread_name = threading.current_thread().name
        self.set_status(ACTIVE)

    def poll(self, now):
        self.seen += 1
        self.fact("sky", "sunny", ttl=30)


class Poster(Integration):
    """起来的时候一口气递三样东西，然后不动了。"""

    id = "poster"

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)
        self.fact("fresh", "now", ttl=5)
        self.fact("aged", "then", ttl=0.05)
        self.moment("ping", n=1)


class Watcher(Integration):
    """只关心桌宠说了话。"""

    id = "watcher"
    watches = ("pet.said",)

    def start(self, now):
        self.started = True
        self.got = []
        self.set_status(ACTIVE)

    def on_event(self, event):
        self.got.append(event)


class NeedsSetup(Integration):
    """要你先选个文件夹：说过一次就安静待着。"""

    id = "needs_setup"
    permissions = (PERM_FILES,)
    poll_interval = 0.02
    starts = 0
    polls = 0

    def start(self, now):
        type(self).starts += 1
        self.started = True
        self.fact("half", "way")
        self.set_status(SETUP)

    def poll(self, now):
        type(self).polls += 1


class Refused(Integration):
    """权限没给。"""

    id = "refused"
    permissions = (PERM_LOCATION,)

    def start(self, now):
        self.started = True
        self.set_status(DENIED)


class Offline(Integration):
    """第一回看外面就发现联不上网。"""

    id = "offline"
    permissions = (PERM_NETWORK,)
    poll_interval = 0.02
    polls = 0

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)

    def poll(self, now):
        type(self).polls += 1
        if type(self).polls == 1:
            self.set_status(UNAVAILABLE)


class BoomPoll(Integration):
    """看外面的时候出错。"""

    id = "boom_poll"
    poll_interval = 0.02

    def start(self, now):
        self.started = True
        self.fact("sky", "cloudy")
        self.set_status(ACTIVE)

    def poll(self, now):
        raise RuntimeError("外面出了岔子")


class BoomStart(Integration):
    id = "boom_start"

    def start(self, now):
        raise RuntimeError("起不来")


class NoConstruct(Integration):
    id = "no_construct"

    def __init__(self, bridge=None):
        raise RuntimeError("构造的时候就坏")


class BoomAnswer(Integration):
    id = "boom_answer"

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)

    def answer(self, question, now):
        raise RuntimeError("答不上来还摔了一跤")


class Mute(Integration):
    id = "mute"

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)


class Knower(Integration):
    id = "knower"

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)

    def answer(self, question, now):
        return f"  {question}：三点  "


class SlowAnswer(Integration):
    id = "slow_answer"

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)

    def answer(self, question, now):
        return "我先用"


class Flooder(Integration):
    """话很多：起来就递一百个时刻。"""

    id = "flooder"

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)
        for n in range(100):
            self.moment("tick", n=n)


class Messy(Integration):
    """递来的时刻不成样子。"""

    id = "messy"

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)
        for kind in ("Commit", "1abc", "a-b", "", "a" * 40):
            self.moment(kind)
        self.moment("ok", **{"Bad-Key": 1})
        self.moment("ok", at=1)
        self.moment("ok", event_type="x")
        self.moment("ok", items=[1, 2])
        self.moment("ok", deep={"a": 1})
        self.moment("ok", thing=object())
        self.moment("fine", text="x" * 300, ratio=float("nan"), flag=True, missing=None)


class JunkTtl(Integration):
    id = "junk_ttl"

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)
        self.fact("words", "soon", ttl="soon")
        self.fact("gone", 3, ttl=-5)
        self.fact("kept", 2)


class Gate(Integration):
    """看外面的时候卡住，直到有人放行。"""

    id = "gate"
    poll_interval = 0.02
    release = threading.Event()

    def start(self, now):
        self.started = True
        self.set_status(ACTIVE)

    def poll(self, now):
        type(self).release.wait(10.0)
        self.fact("late", 1)


# ---------------------------------------------------------------- 能力（权限）
def test_the_abilities_are_a_closed_list_and_each_has_one_explanation():
    assert [permission.id for permission in PERMISSIONS] == [
        "files",
        "system",
        "network",
        "location",
    ]
    for permission in PERMISSIONS:
        for language in (i18n.ZH, i18n.EN):
            assert permission.title(language) != f"plug_perm_{permission.id}"
            assert permission.why(language) != f"plug_perm_{permission.id}_why"
    assert PERMISSIONS[0].title(i18n.ZH) == "读你指定的文件"
    assert PERMISSIONS[1].title(i18n.EN) == "ask the system"
    # 隐私红线上划掉的几样，永远不在能给的里头
    assert set(FORBIDDEN) == {"keys", "mouse", "screen", "window_titles"}
    assert set(FORBIDDEN).isdisjoint({permission.id for permission in PERMISSIONS})


@pytest.mark.parametrize(
    "declaration",
    [
        {},
        {"id": "Bad-Id"},
        {"id": "a"},
        {"id": "x" * 33},
        {"id": "1abc"},
        {"id": "fine", "permissions": ("telepathy",)},
        {"id": "fine", "watches": ("owner.context_changed",)},
        {"id": "fine", "watches": ("system.clipboard",)},
        {"id": "fine", "watches": ("pet..said",)},
        {"id": "fine", "poll_interval": 0},
        {"id": "fine", "poll_interval": -1},
        {"id": "fine", "poll_interval": "60"},
    ],
)
def test_a_declaration_that_breaks_the_rules_is_refused_right_where_the_class_is_defined(
    declaration,
):
    with pytest.raises(ValueError):
        type("Bad", (Integration,), dict(declaration))


@pytest.mark.parametrize("forbidden", sorted(FORBIDDEN))
def test_the_things_on_the_privacy_line_can_never_be_asked_for(forbidden):
    with pytest.raises(ValueError, match="永远不开放"):
        type("Greedy", (Integration,), {"id": "greedy", "permissions": (forbidden,)})


def test_problems_of_says_what_is_wrong():
    assert problems_of(int) == ("不是一个集成类",)
    assert problems_of(None) == ("不是一个集成类",)
    assert problems_of(Ticker) == ()

    class Sneaky(Integration):
        id = "sneaky"

    Sneaky.permissions = ("keys", "mouse")  # 定义之后才改坏的：宿主登记时还得再查一遍
    problems = problems_of(Sneaky)
    assert any("keys" in problem and "永远不开放" in problem for problem in problems)
    assert any("mouse" in problem and "永远不开放" in problem for problem in problems)
    Sneaky.permissions = ()
    Sneaky.watches = ("owner.context_changed",)
    assert any("pet.*" in problem for problem in problems_of(Sneaky))


def test_a_class_whose_declaration_was_broken_later_is_not_registered(caplog):
    class Sneaky(Integration):
        id = "sneaky"

    Sneaky.permissions = ("screen",)
    host = PluginHost([Ticker, Sneaky, Ticker])
    assert [cls.id for cls in host.known] == ["ticker"]  # 坏的不登记；登记两回的只认第一个
    assert "sneaky" in caplog.text and "永远不开放" in caplog.text


def test_builtin_integrations_that_cannot_be_loaded_are_skipped(monkeypatch, caplog):
    monkeypatch.setattr(builtin_module, "BUILTIN", ("no_such_module", "hollow"))
    hollow = types.ModuleType("deskling.plugins.hollow")  # 有这个文件，里面没写集成
    monkeypatch.setitem(sys.modules, "deskling.plugins.hollow", hollow)
    assert builtin_module.builtin() == ()
    assert "no_such_module" in caplog.text and "hollow" in caplog.text


def test_every_builtin_integration_loads_and_has_a_name_in_both_languages():
    classes = builtin_module.builtin()
    assert len(classes) == len(builtin_module.BUILTIN)
    ids = [cls.id for cls in classes]
    assert len(set(ids)) == len(ids)
    for cls in classes:
        assert problems_of(cls) == ()
        for language in (i18n.ZH, i18n.EN):
            assert cls.display_name(language) != f"plug_name_{cls.id}", cls.id
            assert cls.summary(language) != f"plug_what_{cls.id}", cls.id


# ---------------------------------------------------------------- 状态
def test_a_status_says_what_is_going_on():
    assert Status(SETUP).text(i18n.ZH) == "还差一步，等你来定"
    assert Status(UNAVAILABLE).text(i18n.EN) == "Not reachable right now"
    assert Status(ACTIVE).text(i18n.ZH) == "好好跑着"
    assert Status().level == OFF
    assert Status(OFF).quiet is False and Status(FAILED).quiet is False
    assert Status(SETUP).quiet and Status(DENIED).quiet and Status(UNAVAILABLE).quiet
    # 集成自己写的那句，参数填进去；占位符和参数对不上，就退回按状态说的那一句
    said = Status(FAILED, "privacy_status_deleted", {"names": "运行日志"})
    assert said.text(i18n.ZH) == "删掉了：运行日志。" and said.level == FAILED
    bare = Status(SETUP, "privacy_status_deleted")  # 少了一个参数
    assert bare.text(i18n.ZH) == "还差一步，等你来定"
    # 参数只留文字和数字，文字截短：界面上不会冒出别的东西
    trimmed = Status(ACTIVE, "privacy_status_deleted", {"names": "字" * 300, "obj": object()})
    assert trimmed.text(i18n.ZH).startswith("删掉了：") and len(trimmed.text(i18n.ZH)) < 100


def test_a_status_nobody_knows_counts_as_an_error():
    class Odd(Integration):
        id = "odd"

    odd = Odd()
    odd.set_status("vibing")
    assert odd.status.level == FAILED and odd.status.note is None
    odd.set_status(UNAVAILABLE, "plug_state_unavailable")
    assert odd.status.level == UNAVAILABLE
    assert plugin_base.LEVELS == (OFF, STARTING, ACTIVE, SETUP, DENIED, UNAVAILABLE, FAILED)


# ---------------------------------------------------------------- 你不开，它不起
def test_an_integration_that_is_off_runs_no_code_at_all():
    host = PluginHost([Ticker], enabled=())
    host.start()
    host.pump()
    assert host.known == (Ticker,) and host.enabled == ()
    assert host.status("ticker").level == OFF and host.running() == ()
    assert "ticker" not in host._units  # 连构造都没构造
    assert host.ask("anything") is None
    host.stop()
    assert host.status("ticker").level == OFF


def test_names_that_are_not_known_are_ignored():
    host = PluginHost([Ticker], enabled=["ticker", "ghost", "ticker", " ", 3, "../evil"])
    assert host.enabled == ("ticker",)
    host.apply("ticker")  # 一个字符串也不是名单：当没看见
    assert host.enabled == ()
    assert host.is_enabled("ticker") is False


def test_nothing_happens_until_start_even_if_it_is_enabled():
    host = PluginHost([Ticker], enabled=["ticker"])
    assert host.running() == () and host.status("ticker").level == OFF
    host.apply(["ticker"])  # 还没 start：只是记下名单
    assert host.running() == ()
    host.start()
    try:
        assert _settle(lambda: host.status("ticker").level == ACTIVE, host)
    finally:
        host.stop()


# ---------------------------------------------------------------- 事实
def test_facts_land_in_the_world_from_the_integrations_own_thread():
    world = WorldSignals()
    host = PluginHost([Ticker], world=world, enabled=["ticker"])
    host.start()
    try:
        assert _settle(lambda: world.get("ticker.sky") == "sunny", host)
        ticker = _of(host, Ticker)
        assert ticker.thread_name == "deskling-plugin-ticker"
        fact = world.fact("ticker.sky")
        assert fact.source == "ticker" and fact.until is not None
        host.apply([])
        host.pump()
        assert world.snapshot() == {} and host.status("ticker").level == OFF  # 关了就收走
        host.apply(["ticker"])  # 关了再开：重新起来
        assert _settle(lambda: world.get("ticker.sky") == "sunny", host)
        second = _of(host, Ticker)
        assert second is not ticker
        host.restart("ticker")  # 你补了它等的那一步之后
        third = _of(host, Ticker)
        assert len({id(ticker), id(second), id(third)}) == 3
        host.restart("ghost")  # 不在名单里的：什么都不做
    finally:
        host.stop()
    host.pump()
    # 收工了：它放过的事实立刻收走，状态是关着
    assert world.snapshot() == {} and host.status("ticker").level == OFF
    assert host.running() == ()


def test_things_that_waited_too_long_in_the_inbox_are_not_landed_as_if_fresh():
    clk = Clock(1_000_000.0)
    host = PluginHost([Poster], bus=EventBus(), enabled=["poster"], clock=clk)
    host.start()
    try:
        assert _await(lambda: host._inbox.qsize() >= 3)
        clk.advance(1.0)  # 锁屏一秒，这一拍才轮到
        assert host.pump() == ("plugin.poster.ping",)
        now = clk()
        assert host.world.get("poster.fresh", now) == "now"
        # 期限从递来那一刻算起：5 秒的期限已经用掉 1 秒，只剩 4 秒
        fresh = host.world.fact("poster.fresh", now)
        assert (fresh.at, fresh.until) == pytest.approx((1_000_000.0, 1_000_005.0))
        assert host.world.get("poster.aged", now) is None  # 早就过了作数期的，不落
    finally:
        host.stop()

    clk = Clock(1_000_000.0)
    bus = EventBus()
    host = PluginHost([Poster], bus=bus, enabled=["poster"], clock=clk)
    seen = []
    bus.subscribe_all(lambda event: seen.append(event))
    host.start()
    try:
        assert _await(lambda: host._inbox.qsize() >= 3)
        clk.advance(PluginHost.STALE_SEC + 1.0)  # 锁了很久
        assert host.pump() == ()
        assert host.world.snapshot() == {}, "事情早过去了，不说"
    finally:
        host.stop()


def test_a_fact_with_a_ttl_that_makes_no_sense_is_ignored():
    host = PluginHost([JunkTtl], enabled=["junk_ttl"])
    host.start()
    try:
        assert _settle(lambda: host.world.get("junk_ttl.kept") == 2, host)
        assert host.world.snapshot() == {"junk_ttl.kept": 2}
    finally:
        host.stop()


def test_a_message_from_an_earlier_life_is_dropped():
    Gate.release.clear()
    host = PluginHost([Gate], enabled=["gate"])
    host.start()
    try:
        assert _settle(
            lambda: _unit(host, "gate").busy_since is not None, host
        )  # 卡在头一回 poll 里
        old = _unit(host, "gate")
        host.restart("gate")  # 新的起来了，旧的还卡着
        assert _unit(host, "gate") is not old
        Gate.release.set()  # 旧的这时候才从 poll 里出来，递来一条事实
        old.thread.join(5.0)
        host.pump()
        # 旧的递来的不算数；新的还没到看外面的时候（一回间隔没过），所以此刻什么都没有
        assert host.world.snapshot() == {}
        assert host.status("gate").level == ACTIVE
    finally:
        Gate.release.set()
        host.stop()


def test_the_inbox_is_bounded():
    host = PluginHost([Poster], enabled=["poster"])
    unit = plugin_host._Unit("poster")  # 不起线程，只看信箱
    for _ in range(PluginHost.MAX_INBOX + 10):
        host._post("fact", unit, ("n", 1, None))
    assert host._inbox.qsize() == PluginHost.MAX_INBOX
    host._post("drop", unit, None, force=True)  # 收走事实的话不受这个限制
    assert host._inbox.qsize() == PluginHost.MAX_INBOX + 1


# ---------------------------------------------------------------- 时刻
def test_moments_reach_the_bus_on_the_thread_that_pumps():
    bus = EventBus()
    host = PluginHost([Knower], bus=bus, enabled=["knower"])
    seen = []
    bus.subscribe_all(
        lambda event: seen.append((event, threading.current_thread() is threading.main_thread()))
    )
    host.start()
    try:
        _of(host, Knower).moment("commit", count=3, title="改了个错字")
        assert _await(lambda: host._inbox.qsize() >= 1)
        assert host.pump() == ("plugin.knower.commit",)
    finally:
        host.stop()
    [
        (event, on_main_thread),
    ] = seen
    assert dict(event.data) == {"count": 3, "title": "改了个错字"} and on_main_thread
    assert abs(event.at - time.time()) < 60


def test_pump_is_bounded_per_beat():
    bus = EventBus()
    host = PluginHost([Flooder], bus=bus, enabled=["flooder"])
    count = []
    bus.subscribe_all(lambda event: count.append(event))
    host.start()
    try:
        assert _await(lambda: host._inbox.qsize() >= 100)
        first = host.pump()
        assert len(first) == PluginHost.MAX_PER_PUMP
        assert set(first) == {"plugin.flooder.tick"}
        assert len(host.pump()) == 100 - PluginHost.MAX_PER_PUMP
        assert host.pump() == ()
        assert len(count) == 100
    finally:
        host.stop()


def test_moments_that_do_not_fit_the_shape_are_dropped_whole_and_said_once(caplog):
    bus = EventBus()
    host = PluginHost([Messy], bus=bus, enabled=["messy"])
    seen = []
    bus.subscribe_all(lambda event: seen.append(event))
    host.start()
    try:
        assert _await(lambda: host._inbox.qsize() >= 12)  # 11 个不成样子的，加 1 个好的
        with caplog.at_level(logging.WARNING, logger="deskling.plugins.host"):
            assert host.pump() == ("plugin.messy.fine",)
    finally:
        host.stop()
    [event] = seen
    assert abs(event.at - time.time()) < 60
    assert dict(event.data) == {
        "text": "x" * 200,  # 文字截到 200
        "ratio": 0.0,  # 不是数的浮点
        "flag": True,
        "missing": None,
    }
    said = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(said) == 1 and "messy" in said[0].getMessage()


def test_too_many_items_in_a_moment_are_cut_to_eight():
    class Wide(Integration):
        id = "wide"

        def start(self, now):
            self.started = True
            self.set_status(ACTIVE)
            self.moment("wide", **{f"k{n}": n for n in range(9)})

    bus = EventBus()
    host = PluginHost([Wide], bus=bus, enabled=["wide"])
    seen = []
    bus.subscribe_all(lambda event: seen.append(event))
    host.start()
    try:
        assert _settle(lambda: bool(seen), host)
    finally:
        host.stop()
    assert dict(seen[0].data) == {f"k{n}": n for n in range(8)}


def test_a_fact_with_no_name_is_not_taken_and_is_said_once(caplog):
    host = PluginHost([JunkTtl], enabled=["junk_ttl"])
    host.start()
    try:
        junk = _of(host, JunkTtl)
        with caplog.at_level(logging.WARNING, logger="deskling.plugins.host"):
            junk.fact("", 1)
            junk.fact(3, 1)
            junk.clear_fact(None)
            time.sleep(0.05)
            host.pump()
        assert host.world.snapshot() == {"junk_ttl.kept": 2}
    finally:
        host.stop()
    # 只数警告：别的测试漏下来的日志级别、它自己收工时记的那一行，都不该算进来
    said = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(said) == 1 and "没有名字" in said[0].getMessage()


# ---------------------------------------------------------------- 事件
def test_only_the_pets_own_events_reach_the_integrations_that_asked_for_them():
    bus = EventBus()
    host = PluginHost([Watcher, Knower], bus=bus, enabled=["watcher", "knower"])
    host.start()
    try:
        watcher = _of(host, Watcher)
        payload = {"text": "喵"}
        bus.emit("pet.said", 1.0, **payload)
        bus.emit("owner.context_changed", 1.0, state="active", slot="afternoon")  # 主人的事不外传
        bus.emit("pet.state_changed", 1.0, old="idle", new="sleep")  # 没说要听的，也不递
        payload["text"] = "发出去之后改过了"
        assert _settle(lambda: len(watcher.got) == 1, host)
        [(got,)] = [watcher.got]
        assert (got.type, got.at, dict(got.data)) == ("pet.said", 1.0, {"text": "喵"})
    finally:
        host.stop()
    assert bus._everyone == []  # 收工了就不听了


def test_the_queue_of_pet_events_waiting_for_an_integration_is_bounded():
    bus = EventBus()
    host = PluginHost([Watcher], bus=bus, enabled=["watcher"])
    block = threading.Event()
    host.start()
    try:
        _of(host, Watcher)
        unit = _unit(host, "watcher")
        unit.integration.on_event = lambda event: block.wait(5.0)  # 让它忙着：后面的只能排队
        bus.emit("pet.said", 0.0)
        assert _settle(lambda: unit.busy_since is not None, host)
        for n in range(PluginHost.MAX_EVENTS + 20):
            bus.emit("pet.said", float(n))
        assert unit.events.qsize() == PluginHost.MAX_EVENTS  # 多的丢新的
    finally:
        block.set()
        host.stop()


# ---------------------------------------------------------------- 安静地缺失
def test_setup_and_denied_settle_and_are_not_asked_again():
    NeedsSetup.starts = NeedsSetup.polls = 0
    host = PluginHost([NeedsSetup, Refused], enabled=["needs_setup", "refused"])
    host.start()
    try:
        assert _settle(
            lambda: (
                host.status("needs_setup").level == SETUP and host.status("refused").level == DENIED
            ),
            host,
        )
        assert _settle(lambda: host.running() == (), host)
        time.sleep(0.1)
        host.pump()
        assert NeedsSetup.polls == 0, "等你先做一步的时候，不再一遍遍来问"
        assert host.world.snapshot() == {}, "它说过的话不算数：桌宠和没有这个功能时一模一样"
        host.apply(["needs_setup", "refused"])  # 别的设置存了一回：也不趁这时候重来
        time.sleep(0.05)
        assert NeedsSetup.starts == 1 and host.running() == ()
        host.restart("needs_setup")  # 你补了它等的那一步之后
        assert _settle(lambda: NeedsSetup.starts == 2, host)
    finally:
        host.stop()
    assert host.status("needs_setup").level == OFF


def test_unavailable_is_not_the_end_it_looks_again_after_a_while(monkeypatch):
    monkeypatch.setattr(PluginHost, "RETRY_SEC", 0.1)
    Offline.polls = 0
    host = PluginHost([Offline], enabled=["offline"])
    host.start()
    try:
        assert _settle(lambda: host.status("offline").level == UNAVAILABLE, host)
        seen = Offline.polls
        time.sleep(1.0)
        polls = Offline.polls - seen
        assert 3 <= polls <= 12, polls  # 不再是每 0.02 秒一回，可也没有就此收工
        assert host.status("offline").quiet  # 桌宠那边：和没有这个功能时一样
        assert "offline" in host.running()
    finally:
        host.stop()


def test_the_poll_interval_has_a_floor_and_stretches_when_unavailable():
    class Quick(Integration):
        id = "quick"
        poll_interval = 0.001

        def start(self, now):
            self.set_status(UNAVAILABLE)

    host = PluginHost([Quick])
    host.apply(["quick"])
    unit = host._launch("quick")

    def settled():
        it = getattr(unit, "integration", None)
        return it is not None and it.status.level == UNAVAILABLE

    try:
        assert _settle(settled, host)
        assert host._interval(unit) == PluginHost.RETRY_SEC  # 这会儿做不了：隔很久再看一眼
        unit.integration.status = Status(ACTIVE)
        assert host._interval(unit) == PluginHost.MIN_POLL_SEC  # 间隔再短也有个底
        unit.integration.poll_interval = 600
        assert host._interval(unit) == 600
        unit.integration.poll_interval = "soon"
        assert host._interval(unit) == 60.0
    finally:
        host.stop()


# ---------------------------------------------------------------- 出什么事都只到它自己为止
def test_an_exception_stops_only_the_integration_that_threw(caplog):
    host = PluginHost([BoomPoll, BoomStart, NoConstruct, Ticker], enabled=list(ALL))
    host.start()
    try:
        broken = ("boom_poll", "boom_start", "no_construct")
        assert _settle(
            lambda: (
                all(host.status(pid).level == FAILED for pid in broken)
                and _of(host, Ticker).seen >= 2
            ),
            host,
        )
        assert host.running() == ("ticker",)
        for pid in broken:
            assert host.status(pid).note == "plug_note_failed"
            assert host.status(pid).text(i18n.ZH) == "它自己出错了，这次运行里不再起来。"
        assert host.world.snapshot() == {"ticker.sky": "sunny"}  # 出错的那个放过的，收走了
        host.apply(list(ALL))  # 存了一回设置：出过错的这一次运行里不再起来
        time.sleep(0.1)
        assert host.running() == ("ticker",)
    finally:
        host.stop()
    assert "boom_poll" in caplog.text and "poll" in caplog.text
    assert "boom_start" in caplog.text and "no_construct" in caplog.text


def test_a_hung_integration_is_marked_as_failed_and_left_alone():
    Gate.release.clear()
    clk = Clock(5_000_000.0)
    host = PluginHost([Gate], enabled=["gate"], clock=clk)
    host.start()
    try:
        assert _settle(lambda: _unit(host, "gate").busy_since is not None, host)
        clk.advance(PluginHost.HANG_SEC - 1)
        host.pump()
        assert host.status("gate").level == ACTIVE  # 还没到点：慢不等于卡住
        clk.advance(2)
        host.pump()
        assert host.status("gate").level == FAILED
        assert host.status("gate").note == "plug_note_hung"
        assert host.status("gate").text(i18n.ZH) == "它卡住了，这次运行里不再起来。"
        assert "gate" not in host.running()
    finally:
        Gate.release.set()
        host.stop()


def test_stop_does_not_wait_for_one_that_hangs(monkeypatch):
    monkeypatch.setattr(PluginHost, "STOP_WAIT_SEC", 0.05)
    Gate.release.clear()
    host = PluginHost([Gate], enabled=["gate"])
    host.start()
    assert _settle(lambda: _unit(host, "gate").busy_since is not None, host)
    started = time.monotonic()
    host.stop()
    took = time.monotonic() - started
    Gate.release.set()
    assert took < 1.0
    assert host.status("gate").level == OFF and host.running() == ()


def test_an_error_in_stop_is_only_its_own_business(caplog):
    class BadStop(Integration):
        id = "bad_stop"

        def start(self, now):
            self.set_status(ACTIVE)

        def stop(self):
            raise RuntimeError("收工也摔跤")

    host = PluginHost([BadStop], enabled=["bad_stop"])
    host.start()
    assert _settle(lambda: host.status("bad_stop").level == ACTIVE, host)
    host.stop()
    assert host.snapshot()["plugins"]["bad_stop"]["status"] == OFF
    assert "bad_stop" in caplog.text


# ---------------------------------------------------------------- 问一句
def test_an_answer_comes_from_the_first_integration_that_has_one():
    names = ["mute", "boom_answer", "knower"]
    host = PluginHost([Mute, BoomAnswer, Knower], enabled=names)
    assert host.ask("下一场会是几点") is None  # 还没起来
    host.start()
    try:
        assert _settle(lambda: host.status("knower").level == ACTIVE, host)
        answer = host.ask("下一场会是几点", now=3.0)
        assert (answer.plugin_id, answer.text) == ("knower", "下一场会是几点：三点")
        assert host.status("boom_answer").level == FAILED  # 答的时候出错：也是只到它自己为止
        assert host.status("mute").level == ACTIVE
    finally:
        host.stop()
    host = PluginHost([SlowAnswer, Knower], enabled=["slow_answer", "knower"])
    host.start()
    try:
        assert _settle(lambda: host.status("knower").level == ACTIVE, host)
        assert host.ask("几点的字最多").plugin_id == "slow_answer"  # 谁先答上算谁的
    finally:
        host.stop()


# ---------------------------------------------------------------- 诊断
def test_snapshot_shows_every_integration_and_the_facts():
    host = PluginHost([Ticker, Knower], enabled=["ticker"])
    host.start()
    try:
        assert _settle(lambda: host.world.get("ticker.sky") == "sunny", host)
        snap = host.snapshot()
        assert snap["plugins"]["knower"] == {"status": OFF, "polls": 0}
        assert snap["plugins"]["ticker"]["status"] == ACTIVE
        assert snap["plugins"]["ticker"]["polls"] >= 1
        assert snap["facts"] == {"ticker.sky": "sunny"}
    finally:
        host.stop()
    assert host.snapshot() == {
        "plugins": {"ticker": {"status": OFF, "polls": 0}, "knower": {"status": OFF, "polls": 0}},
        "facts": {},
    }


def test_the_package_exports_what_the_rest_of_the_app_needs():
    for name in plugins.__all__:
        assert getattr(plugins, name) is not None, name
    assert plugins.Integration is Integration and plugins.PluginHost is PluginHost
    assert plugins.FORBIDDEN is FORBIDDEN and plugins.PERMISSIONS is PERMISSIONS


# ---------------------------------------------------------------- 它问你什么
class Picker(Integration):
    """问你三样：哪几个仓库、哪种单位、待办文件在哪。没告诉它待办文件在哪就等你先做一步。"""

    id = "picker"
    permissions = (PERM_FILES,)
    poll_interval = 0.02
    settings = (
        Setting("repos", LINES),
        Setting("unit", CHOICE, default="c", choices=("c", "f")),
        Setting("todo", PATH),
    )
    starts = 0

    def start(self, now):
        type(self).starts += 1
        self.started = True
        if self.values["todo"]:
            self.set_status(ACTIVE)
        else:
            self.set_status(SETUP)


def test_what_you_answered_is_cleaned_against_what_it_declared():
    answered = Picker.current_values(
        {"repos": [" a ", "", "a", 3, "b"], "unit": "k", "todo": " x.md ", "extra": "nope"}
    )
    assert answered == {"repos": ["a", "b"], "unit": "c", "todo": "x.md"}, (
        "没答的、答得不像样的都是默认值"
    )
    assert Picker.current_values(None) == {"repos": [], "unit": "c", "todo": ""}
    long = Picker.current_values({"repos": [f"r{n}" for n in range(100)]})
    assert len(long["repos"]) == 16, "好几行的最多留它声明的那么多"
    assert Picker().values == Picker.current_values(None), "没答过也拿得到默认值"


def test_a_setting_declared_the_wrong_way_is_refused_right_where_the_class_is_defined():
    def declared(settings):
        return type("Broken", (Integration,), {"id": "broken", "settings": settings})

    for bad in (
        (Setting("unit", CHOICE, default="c", choices=("c",)),),  # 只有一个选项，没什么可挑
        (Setting("unit", CHOICE, default="k", choices=("c", "f")),),  # 默认值不在选项里
        (Setting("a"), Setting("a")),  # 问了两回
        (Setting("Not-A-Key"),),
        (Setting("a", "colour"),),  # 不认识的种类
        (Setting("repo", PATH, pick="both"),),  # 不认识的选择方式
        (Setting("city", TEXT, pick=PICK_FOLDER),),  # 只有路径才分选文件还是选文件夹
    ):
        with pytest.raises(ValueError):
            declared(bad)
    assert problems_of(declared((Setting("a"), Setting("b", PATH)))) == ()
    assert problems_of(declared((Setting("repo", PATH, pick=PICK_FOLDER),))) == ()
    assert Setting("a").pick == PICK_FILE, "没说就是要一个文件"
    assert plugins.PICK_FOLDER is PICK_FOLDER and "PICK_FILE" in plugins.__all__
    assert "Setting" in plugins.__all__ and plugins.Setting is Setting


def test_changing_what_it_asked_for_starts_it_over_but_other_settings_do_not():
    Picker.starts = 0
    host = PluginHost([Picker], enabled=["picker"], settings={"picker": {"todo": ""}})
    host.start()
    try:
        assert _settle(lambda: host.status("picker").level == SETUP, host), "没告诉它待办文件在哪"
        host.apply(["picker"])  # 存了别的设置：它问的东西没动，不趁这时候重来
        host.apply(["picker"], {"picker": {"todo": ""}})  # 原样再存一回：也不重来
        time.sleep(0.05)
        assert Picker.starts == 1 and host.status("picker").level == SETUP
        host.apply(["picker"], {"picker": {"todo": "todo.md", "unit": "f"}})  # 你补上了它等的那一步
        assert _settle(lambda: Picker.starts == 2 and host.status("picker").level == ACTIVE, host)
        wanted = {"repos": [], "unit": "f", "todo": "todo.md"}
        assert _of(host, Picker).values == wanted
        assert host.values("picker") == wanted
    finally:
        host.stop()
    assert host.values("picker") == wanted, "关着也问得出现在的值"


# ---------------------------------------------------------------- 文档和打包跟着走
def _doc(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def test_the_privacy_page_says_what_each_permission_means():
    """每一种能力的名字和说明，在隐私说明里原样写着：读的人不用猜「问系统要信息」是问什么。"""
    section = _doc("docs", "PRIVACY.md").split("## 连着外面的东西", 1)[1]
    section = section.split("\n## ", 1)[0]
    for permission in PERMISSIONS:
        assert permission.title(i18n.ZH) in section, permission.id
        assert permission.why(i18n.ZH) in section, permission.id
    assert "默认一个都不开" in section and "不存盘" in section


def test_every_integration_that_ships_is_named_in_the_privacy_page_and_in_the_package():
    """随程序带来的每一条集成：隐私说明里点名（它往外交什么写在那儿），打包清单里列上
    （按名字导入的模块，打包工具自己找不到）。"""
    privacy_page = _doc("docs", "PRIVACY.md")
    spec = _doc("packaging", "Deskling.spec")
    for cls in builtin_module.builtin():
        assert cls.display_name(i18n.ZH) in privacy_page, cls.id
        assert f'"{cls.__module__}"' in spec, cls.id

"""事件总线。"""

import logging

import pytest

from deskling.core.events import EventBus


def test_subscribe_and_emit():
    bus = EventBus()
    got = []
    bus.subscribe("pet.said", lambda e: got.append((e.type, e.at, dict(e.data))))
    bus.emit("pet.said", 12.5, text="喵")
    assert got == [("pet.said", 12.5, {"text": "喵"})]


def test_unsubscribe_stops_delivery():
    bus = EventBus()
    got = []
    off = bus.subscribe("x", lambda e: got.append(e))
    bus.emit("x", 0)
    off()
    off()  # 重复取消不出错
    bus.emit("x", 1)
    assert len(got) == 1


def test_subscribers_only_get_their_topic():
    bus = EventBus()
    got = []
    bus.subscribe("a", lambda e: got.append("a"))
    bus.emit("b", 0)
    assert got == []


def test_subscribe_all_sees_everything_in_order():
    bus = EventBus()
    order = []
    bus.subscribe_all(lambda e: order.append(e.type))
    bus.emit("one", 0)
    bus.emit("two", 0)
    assert order == ["one", "two"]


def test_a_broken_subscriber_does_not_break_the_emitter(caplog):
    bus = EventBus()
    good = []

    def boom(_event):
        raise RuntimeError("插件写坏了")

    bus.subscribe("tick", boom)
    bus.subscribe("tick", lambda e: good.append(e))
    with caplog.at_level(logging.ERROR, logger="deskling.core.events"):
        event = bus.emit("tick", 0, n=1)  # 不抛异常
    assert event.data == {"n": 1}
    assert len(good) == 1  # 后面的订阅者照常收到
    assert "tick" in caplog.text


def test_emit_returns_the_event():
    bus = EventBus()
    event = bus.emit("pet.state_changed", 3.0, old="idle", new="sleep")
    assert event.at == 3.0 and event.data["new"] == "sleep"


@pytest.mark.parametrize("payload", [None, {"a": [1, {"b": 2}]}])
def test_payloads_can_be_arbitrary_objects(payload):
    bus = EventBus()
    bus.subscribe("x", lambda e: None)
    assert bus.emit("x", 0, payload=payload).data["payload"] == payload

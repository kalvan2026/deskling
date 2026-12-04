"""事件总线：桌宠身上发生的事在这里广播，剧情、成就、插件都靠订阅它。

sim 只负责发事件，不关心谁在听。订阅者的异常会被隔离，一个写坏的插件
不会把桌宠主循环带崩。

事件名用 ``域.动作``，目前有（data 为关键字参数）：

======================  ==========================================================
事件                    data
======================  ==========================================================
``pet.state_changed``   ``old`` 旧状态, ``new`` 新状态, ``kind`` 睡眠种类（仅入睡时）
``pet.said``            ``text`` 说的那句话
``pet.patted``          ``x`` ``y`` 点击位置（窗口坐标）
``pet.picked_up``       （无）
``pet.dropped``         （无）
``pet.landed``          （无）
``pet.commanded``       ``action`` 指令名
``pet.character_changed`` ``character`` 新角色 id
``pet.variant_changed`` ``variant`` 新形态 id
``pet.mute_changed``    ``muted`` 当前是否静音
======================  ==========================================================
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Event:
    type: str
    at: float  # 发生时刻（time.time()）
    data: Mapping[str, Any] = field(default_factory=dict)


Handler = Callable[[Event], None]
Unsubscribe = Callable[[], None]


class EventBus:
    """同步、进程内的事件总线。"""

    def __init__(self) -> None:
        self._handlers: Dict[str, List[Handler]] = {}
        self._everyone: List[Handler] = []

    def subscribe(self, event_type: str, handler: Handler) -> Unsubscribe:
        """订阅某类事件，返回取消订阅的函数。"""
        self._handlers.setdefault(event_type, []).append(handler)

        def _unsubscribe() -> None:
            bucket = self._handlers.get(event_type, [])
            if handler in bucket:
                bucket.remove(handler)

        return _unsubscribe

    def subscribe_all(self, handler: Handler) -> Unsubscribe:
        """订阅所有事件（调试、行为轨迹录制用）。"""
        self._everyone.append(handler)

        def _unsubscribe() -> None:
            if handler in self._everyone:
                self._everyone.remove(handler)

        return _unsubscribe

    def emit(self, event_type: str, at: float, **data: Any) -> Event:
        """广播一个事件。订阅者抛异常只记日志，不向外传播。"""
        event = Event(event_type, at, data)
        for handler in list(self._handlers.get(event_type, ())) + list(self._everyone):
            try:
                handler(event)
            except Exception:  # noqa: BLE001 - 订阅者的问题不该拖垮发射方
                log.exception("事件 %s 的订阅者出错", event_type)
        return event

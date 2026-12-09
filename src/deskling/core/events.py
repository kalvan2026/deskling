"""事件总线：桌宠身上发生的事在这里广播，剧情、成就、插件都靠订阅它。

sim 只负责发事件，不关心谁在听。订阅者的异常会被隔离，一个写坏的插件
不会把桌宠主循环带崩。

事件名用 ``域.动作``，目前有（data 为关键字参数）：

=========================  ==========================================================
事件                       data
=========================  ==========================================================
``pet.state_changed``      ``old`` 旧状态, ``new`` 新状态, ``kind`` 睡眠种类（仅入睡时）
``pet.said``               ``text`` 说的那句话
``pet.patted``             ``x`` ``y`` 点击位置（窗口坐标）
``pet.picked_up``          （无）
``pet.dropped``            （无）
``pet.landed``             ``x`` 落地的屏幕 x
``pet.commanded``          ``action`` 指令名
``pet.character_changed``  ``character`` 新角色 id
``pet.variant_changed``    ``variant`` 新形态 id
``pet.mute_changed``       ``muted`` 当前是否静音
``pet.outfit_changed``     ``slot`` 哪个位置, ``accessory`` 新挑的那件（摘了是 ``None``）
``pet.entered``            （无）开机走进来，走到了老地方
``pet.exited``             （无）谢幕走完了
``pet.owner_back``         （无）主人离开后回来了
``pet.owner_returned``     ``away_sec`` 离开了多久, ``tier`` short / medium / long / day
``pet.bond_level_up``      ``level`` 新等级, ``name`` 等级名
``pet.purr_started``       ``streak`` 一分钟里连着摸到第几次（最多 6）
``pet.purr_stopped``       （无）
``pet.focus_changed``      ``on`` 进入还是退出专注模式
``pet.pomodoro``           ``kind`` started / work_done / break_done / stopped,
                           ``remaining`` 还剩几秒, ``completed`` 一共完成了几个
``pet.story_started``      ``beat`` 片段 id, ``replay`` 是不是回看
``pet.story_ended``        ``beat``, ``replay``, ``skipped`` 是不是被打断的
``pet.story_cancelled``    ``beat`` 先搁下的那段（不算看过，以后还会放）
``pet.choices``            ``beat``（灯谜时是 ``riddle``）, ``options`` ``[(id, 文字), …]``,
                           ``timeout`` 等几秒
``pet.choice_made``        ``beat``, ``choice`` 选的哪个, ``flag`` 记下的标记
``pet.npc``                ``npc`` 配角 id, ``on`` 上场还是退场
``pet.item_given``         ``item`` 纪念物 id
``pet.item_found``         ``item``, ``emoji``, ``label``：它叼回来一件小东西，或者猜对灯谜赢来的
``pet.riddle_ended``       ``festival`` 节日 id, ``answered`` 你答没答
``pet.fool``               ``fool`` 玩笑 id, ``act`` 花样：愚人节的一个小玩笑开始了
``pet.weekly_report``      ``report`` 上一周的小报（behavior/report.py 的 WeeklyReport）
``pet.clock_shifted``      ``seconds`` 时针往回跳了多少秒（负数）
``owner.context_changed``  ``state`` 主人状态, ``slot`` 时段, ``late_night``, ``idle_sec``
``plugin.<id>.<kind>``     集成递来的时刻：``<id>`` 是哪条集成，``<kind>`` 是什么事（``commit``），
                           data 是它自己带的几项文字和数字（最多 8 项），不带主人的内容
=========================  ==========================================================

事件里只带时间、状态和它自己的动作，**不带**任何主人的内容：没有按键、没有鼠标
轨迹、没有屏幕和窗口信息，也没有对话原文。

事件什么时候发、带什么，都记在 ``docs/EXTENSION.md`` 里；要加新事件先去那里看一眼。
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

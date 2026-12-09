"""发呆时的小动作：伸懒腰、理毛、追蝴蝶（过年那阵子还会拿小扫帚扫尘）。

这不是新的行为状态。状态机还是原来那套（发呆就是发呆），这里只是决定
「这一次发呆，画面换成哪个小动作」——动作只在发呆的时段里替换画面，
发呆一结束立刻交还给原来的帧。所以行为轨迹一点不变，多出来的只是画面。

「眼神跟随」（发呆时眼珠朝鼠标偏一点）在 render/gaze.py。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

IDLE_ACTIONS = ("stretch", "groom", "chase")
FRIEND_ACTIONS = ("chase",)  # 这些要熟络之后才有（行为/sim 那边按羁绊等级放行）：刚来那几天还不敢追

ACTION_CHANCE = 0.2  # 每次发呆有多大概率做一个小动作
ACTION_SEC = 2.4  # 一个小动作放多久
ACTION_DELAY_SEC = 0.5  # 发呆开始后先稳一会儿再动，不然刚停下就抽一下


@dataclass
class IdleActionScheduler:
    """「闲不住」调度器：发呆时偶尔安排一个小动作。

    ``tick`` 每拍调一次，返回 ``(此刻画面该用的状态, 刚刚开始的动作)``。
    刚开始的动作不是 None 时，外面可以顺手做点事（比如让它变得好奇）。
    用自己的随机数发生器，不碰 sim 的——不然会把它后面抽的台词、爱心数全推移。

    ``tick`` 的 ``extra`` 是「只在某段时间有」的动作（比如年味期的扫尘）：
    每次发呆开始时看一眼，和平时那几个一起抽。``close`` 是「跟主人熟了」：熟了才有
    ``FRIEND_ACTIONS`` 里那几个，没熟就抽不到。
    """

    rng: random.Random = None  # type: ignore[assignment]
    _current: Optional[str] = None
    _until: float = 0.0
    _pending: Optional[str] = None
    _start_at: float = 0.0
    _was_idle: bool = False

    def __post_init__(self) -> None:
        if self.rng is None:
            self.rng = random.Random()

    @property
    def current(self) -> Optional[str]:
        return self._current

    def tick(
        self,
        sim_state: str,
        now: float,
        extra: Sequence[str] = (),
        close: bool = False,
    ) -> Tuple[str, Optional[str]]:
        """推进调度器。不是在发呆的话，一切立刻作废。

        ``extra`` 是这一刻额外可抽的小动作。抽不抽、抽哪个，和平时的动作一视同仁：
        年味期里扫尘是「偶尔多出来的一下」，不是每回发呆都扫。
        """
        if sim_state != "idle":
            self._current = self._pending = None
            self._was_idle = False
            return sim_state, None

        started: Optional[str] = None
        if not self._was_idle:  # 刚开始发呆：掷一次骰子决定这次做不做动作
            self._was_idle = True
            self._current = None
            self._pending = None
            if self.rng.random() < ACTION_CHANCE:
                base = (
                    IDLE_ACTIONS
                    if close
                    else tuple(a for a in IDLE_ACTIONS if a not in FRIEND_ACTIONS)
                )
                pool = base + tuple(a for a in extra if a and a not in IDLE_ACTIONS)
                self._pending = self.rng.choice(pool)
                self._start_at = now + ACTION_DELAY_SEC
        if self._current is not None:
            if now >= self._until:
                self._current = None
        elif self._pending is not None and now >= self._start_at:
            self._current, self._pending = self._pending, None
            self._until = now + ACTION_SEC
            started = self._current
        return (self._current or "idle"), started

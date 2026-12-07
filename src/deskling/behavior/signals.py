"""主人状态：只凭「键鼠空闲了多少秒」这一个数字，猜主人此刻在做什么。

**隐私红线。** 这个模块只接收数字：每次 ``update(now, idle_sec)`` 传进来
一个时间戳和一个空闲秒数，别的什么都不知道、也什么都拿不到。它不读按键、
不读鼠标位置、不看屏幕、不看窗口标题，也不联网。``tests/test_privacy_guard.py``
里有一条测试守着：这个文件的 import 只允许是标准库里这几个纯计算的模块。

四种判断，拼成一个「此刻」（``OwnerContext``）::

    连续工作   focusing   最近一分钟里，大部分时间都有键鼠输入
    长时间离开  away       空闲超过 away_sec（和它睡下等你同一个门槛）
    深夜       late_night 23 点到次日 5 点
    时段       slot       早晨 / 午后 / 傍晚 / 深夜

判断结果通过事件总线 ``owner.context_changed`` 广播出去，谁爱听谁听。

它怎么回应在别处（``behavior/respond.py`` 和 ``behavior/sim.py``）：你连续工作时
它进入专注模式——走到屏幕下角看书，不冒泡、不叫、不小憩；停下来时回到平时的节奏。
这里只负责「猜」，一行回应的代码都没有。
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional, Tuple

from deskling.behavior.lines import active_time_tags

ACTIVE_SEC = 5.0  # 空闲不到这么多秒，算「刚刚还在输入」
FOCUS_WINDOW_SEC = 60.0  # 看最近这么久
FOCUS_RATIO = 0.6  # 这段时间里至少这么大的比例在输入，才算连续工作
FOCUS_MIN_SAMPLES = 10  # 至少攒够这么多采样再下结论，刚启动时不说人家在专注
AWAY_SEC = 300.0  # 离开这么久算「长时间离开」
UNKNOWN_AFTER_SEC = 12.0  # 空闲一直是精确的 0 这么久：这个系统读不到空闲时间

STATE_ACTIVE = "active"
STATE_FOCUSING = "focusing"
STATE_AWAY = "away"
STATE_UNKNOWN = "unknown"

STATE_LABELS = {
    STATE_ACTIVE: "在场",
    STATE_FOCUSING: "连续工作中",
    STATE_AWAY: "离开了",
    STATE_UNKNOWN: "读不到键鼠空闲",
}


@dataclass(frozen=True)
class OwnerContext:
    """主人此刻的状态。它是不可变的快照，可以放心到处传。"""

    state: str
    slot: str  # morning / afternoon / evening / late_night
    late_night: bool
    idle_sec: float

    def same_situation(self, other: Optional[object]) -> bool:
        """和上一刻比，情形（状态、时段、深夜）有没有变。空闲秒数变了不算。"""
        if not isinstance(other, OwnerContext):
            return False
        return (self.state, self.slot, self.late_night) == (
            other.state,
            other.slot,
            other.late_night,
        )

    def describe(self) -> str:
        return f"{STATE_LABELS.get(self.state, self.state)}（{self.slot}，空闲 {self.idle_sec:.0f} 秒）"


class OwnerSignals:
    """把一串空闲秒数变成 ``OwnerContext``。"""

    def __init__(self, *, away_sec: float = AWAY_SEC, clock=time.time) -> None:
        self._away_sec = max(10.0, float(away_sec or AWAY_SEC))
        self._samples: Deque[Tuple[float, bool]] = deque()  # (时刻, 那一刻是否在输入)
        self._last_sample_at: Optional[float] = None
        self._prev_idle: Optional[float] = None  # 上一个采样的空闲秒数
        self._zero_since: Optional[float] = None  # 空闲从什么时候开始一直是精确的 0
        self.context: Optional[OwnerContext] = None

    def reset(self) -> None:
        """忘了之前的一切（时钟跳变、电脑睡醒之后）。"""
        self._samples.clear()
        self._last_sample_at = self._prev_idle = self._zero_since = None

    def update(self, now: Optional[float] = None, idle_sec: float = 0.0) -> Optional[OwnerContext]:
        """喂进一个空闲秒数。情形变了就返回新的「此刻」，没变返回 None。

        调用方大约每秒调一次；调得太密（半秒以内）会被忽略，免得同一段空闲
        被重复计数。
        """
        now = time.time() if now is None else float(now)
        try:
            idle = float(idle_sec)
        except (TypeError, ValueError):
            idle = 0.0
        if not (idle >= 0.0):  # 负数和 NaN 都当 0
            idle = 0.0

        last = self._last_sample_at
        if last is not None and now - last < 0.5:
            return None
        if last is not None and now - last > 2.0 * FOCUS_WINDOW_SEC:
            self.reset()  # 隔了很久才再来（电脑睡了一觉）：旧样本不作数
        self._last_sample_at = now
        self._samples.append((now, idle < ACTIVE_SEC))

        # 刚恢复输入（上一刻还停着，这一刻动了）：窗口里那些「停着」的样本已经
        # 不代表现在了，清掉，重新数——这样连续打字十秒左右就能认出来
        if idle < ACTIVE_SEC and self._prev_idle is not None and self._prev_idle >= ACTIVE_SEC:
            self._samples.clear()
            self._samples.append((now, True))
        self._prev_idle = idle

        cutoff = now - FOCUS_WINDOW_SEC
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

        if idle == 0.0:
            if self._zero_since is None:
                self._zero_since = now
        else:
            self._zero_since = None
        unknown = self._zero_since is not None and now - self._zero_since >= UNKNOWN_AFTER_SEC

        if unknown:
            state = STATE_UNKNOWN
        elif idle >= self._away_sec:
            state = STATE_AWAY
        elif self._focusing(now):
            state = STATE_FOCUSING
        else:
            state = STATE_ACTIVE

        tags = active_time_tags(now)
        context = OwnerContext(
            state=state,
            slot=tags[0],
            late_night="late_night" in tags,
            idle_sec=idle,
        )
        previous, self.context = self.context, context
        return None if context.same_situation(previous) else context

    def _focusing(self, now: float) -> bool:
        """最近一分钟里，输入所占的时间比例够不够。"""
        samples = self._samples
        if len(samples) < FOCUS_MIN_SAMPLES:
            return False
        engaged = sum(1.0 for _t, on in samples if on)
        return engaged / len(samples) >= FOCUS_RATIO

    @property
    def known(self) -> bool:
        return self.context is not None and self.context.state != STATE_UNKNOWN


__all__ = [
    "OwnerContext",
    "OwnerSignals",
    "STATE_ACTIVE",
    "STATE_AWAY",
    "STATE_FOCUSING",
    "STATE_UNKNOWN",
    "STATE_LABELS",
]

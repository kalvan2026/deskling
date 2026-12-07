"""看着屏幕：锁屏、息屏的时候让桌宠停下来，回来的时候告诉它「刚才你不在多久」。

为什么要它：锁屏之后桌宠其实没人看，可主循环还在一拍一拍地走、台词还在往下发，
等你回来，攒下的那句「你回来啦」也早说完了。隔一会儿问一次「屏幕锁了没、息了没」，
比订阅系统通知省事，三个系统也是同一套逻辑。

这里只有计时和判断，纯 Python：不碰 Qt，也不自己去问系统。问系统的函数
（``platform.screen_locked``、``platform.screen_off``）由调用方传进来；它拿不到答案、
或者出了错，就当「屏幕还亮着」，桌宠照常——这只是锦上添花，不能因为它把桌宠冻住。

只记录「锁了多久」这一个时长，不知道也不保存屏幕上有什么。
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

log = logging.getLogger(__name__)

DEFAULT_INTERVAL = 3.0  # 隔几秒问一次：锁屏之后最多这么久它就停下来


class ScreenWatch:
    """隔一会儿问一次屏幕状态，把答案翻译成三件事：刚锁上、刚回来、不在了多久。

    用法：主循环每一拍先 ``beat(now)`` 报个到，再 ``check(now)``；``check`` 返回 True
    是刚锁上，False 是刚回来，None 是没变化（或者还没到该问的时候）。
    """

    def __init__(self, probe: Callable[[], bool], interval: float = DEFAULT_INTERVAL) -> None:
        self._probe = probe
        self.interval = max(0.5, float(interval))
        self._checked_at: Optional[float] = None  # 上一次问是什么时候；None = 还没问过
        self._last_beat: Optional[float] = None  # 主循环上一拍是什么时候
        self._stalled_at: Optional[float] = None  # 主循环刚停过一阵：停下之前最后一拍的时刻
        self._locked = False
        # 大概是什么时候锁上的。回来之后还留着，调用方正是靠它问出「刚才不在多久」
        self._locked_at: Optional[float] = None

    @property
    def locked(self) -> bool:
        """此刻认不认为屏幕锁着（或者黑着）。"""
        return self._locked

    def beat(self, now: float) -> None:
        """主循环每拍调一次：记下「我还在跑」的时刻。

        和上一拍隔得太久，说明主循环中间停过一阵（电脑睡了一觉、系统卡住）：
        把停下之前那一拍记下来，紧接着的那一次提问会用到它。"""
        last = self._last_beat
        if last is not None and now - last > self.interval:
            self._stalled_at = last
        self._last_beat = now

    def check(self, now: float) -> Optional[bool]:
        """到了该问的时候才问系统。返回状态变没变（见类说明）。"""
        if self._checked_at is not None and now - self._checked_at < self.interval:
            return None
        self._checked_at = now
        stalled_at, self._stalled_at = self._stalled_at, None  # 只有紧接着的这一次提问用得上
        try:
            locked = bool(self._probe())
        except Exception:  # noqa: BLE001 - 问不出来就当屏幕还亮着
            log.debug("问屏幕状态出错，按没锁处理", exc_info=True)
            locked = False
        if locked and not self._locked:
            self._locked = True
            self._locked_at = self._lock_moment(now, stalled_at)
            return True
        if not locked and self._locked:
            self._locked = False
            return False
        return None

    def away_sec(self, now: float) -> float:
        """从锁上到现在多久；从来没锁过就是 0。

        要在 ``check`` 刚返回 False 的那一刻问（它已经把「锁着」改成了「没锁」，
        锁上的时刻却还留着），得到的就是这一趟不在了多久。"""
        if self._locked_at is None:
            return 0.0
        return max(0.0, now - self._locked_at)

    def _lock_moment(self, now: float, stalled_at: Optional[float]) -> float:
        """估计锁上的时刻，宁可估早一点（把「不在」算足，不把回来那一刻算丢）。

        平时：两次提问之间锁上的，按发现的时候往前让一个间隔算。
        主循环刚停过一阵（电脑睡了一觉）：那一整段没人看屏幕，所以从停下之前
        那一拍再往后让一个间隔算——整觉都算进「不在」。两个估计取更早的。"""
        guess = now - self.interval
        if stalled_at is not None:
            guess = min(guess, stalled_at + self.interval)
        return max(0.0, guess)

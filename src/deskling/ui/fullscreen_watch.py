"""看着前台：有没有一个全屏应用在跑（游戏、放映、全屏开会）。

为什么要它：会议免打扰不能只靠日历上的时段——会临时改到别处开、也会有人不开会
只是全屏看片子。前台是不是全屏，是系统最有把握的「别打扰我」信号之一（Windows
的专心助手用的就是同一个接口）。DP-066 的「游戏全屏时不触发快捷键」也用它，
就这一个出处，别再做一份。

问系统要几百毫秒（macOS 那一问要过一遍辅助功能授权的脚本），不能放在界面线程里，
所以这里自己有一条很轻的线程：隔几秒问一次，把答案放在 ``active`` 上。
问不出（授权没给、没有这条路）就当「没有全屏」的上一个答案，桌宠照常——
这只是免打扰的补充信号，不能因为它把桌宠冻住。只放一个「是/否」，
不记窗口名、不记是什么应用、更不记屏幕上有什么。

纯逻辑（计时和判断）和线程分开：``poll`` 是同步的，测试直接调；
``start`` 起的线程只是循环着调它。
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

log = logging.getLogger(__name__)

DEFAULT_INTERVAL = 5.0  # 隔几秒问一次


class FullscreenWatch:
    """隔一会儿问一次「前台全屏了吗」，把答案放在 ``active`` 上。

    用法：``start()`` 起后台线程（或自己每拍调 ``poll(now)``），读 ``active``。
    """

    def __init__(self, probe: Callable[[], Optional[bool]], interval: float = DEFAULT_INTERVAL):
        self._probe = probe
        self.interval = max(1.0, float(interval))
        self.active = False
        self._checked_at: Optional[float] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def poll(self, now: float) -> None:
        """到了该问的时候才问系统（同步的那一步；线程里跑的也是它）。"""
        if self._checked_at is not None and now - self._checked_at < self.interval:
            return
        self._checked_at = now
        try:
            answer = self._probe()
        except Exception:  # noqa: BLE001 - 问不出来就当没有全屏
            log.debug("问全屏状态出错，按没有全屏处理", exc_info=True)
            return
        if isinstance(answer, bool):
            self.active = answer
        # None 是问不出：上一个答案先用着（它过几秒还会再问）

    def start(self) -> None:
        """起后台线程，循环着问。起过的再起不加倍。"""
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="fullscreen-watch")
        self._thread.start()

    def stop(self) -> None:
        """收工：线程在一秒内退出，不卡程序退出。"""
        self._stop.set()

    def _loop(self) -> None:
        from time import monotonic

        while not self._stop.wait(0.2):
            self.poll(monotonic())

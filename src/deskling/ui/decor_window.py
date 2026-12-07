"""节日小物的窗口：右上角挂一盏小红灯笼，左上角贴一张福字。

纯装饰：无边框、透明、置顶、鼠标点不到；藏起来的时候不留定时器。
专注模式（或系统开了「减弱动态效果」）下灯笼不摆、光晕不呼吸，但还亮着——
节日是节日，专注是专注，不打扰就行。

所有跑进 Qt 的回调都包了防护：出错只记日志，不带崩主程序。
"""

from __future__ import annotations

import functools
import logging
import math
import time
import traceback
from typing import Callable, Optional

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from deskling import platform
from deskling.render.decor import LANTERN_H, LANTERN_W, draw_fu, draw_lantern

log = logging.getLogger(__name__)

LANTERN_INSET = 16  # 灯笼离屏幕右沿、上沿多远
FU_INSET = 24  # 福字贴离屏幕左沿、上沿多远
FU_SIZE = 44  # 福字贴（菱形对角线）的大小
LANTERN_HALF_W = 31  # 窗口半宽：光晕半径 30，别把它裁出一条硬边
LANTERN_PAD_TOP = 4  # 挂点离窗口上沿
LANTERN_PAD_BOTTOM = 8  # 流苏下面再留一点
FU_PAD = 6
SWAY_MS = 50  # 灯笼摆动时的拍长
GLOW_SEC = 4.0  # 光晕呼吸一个来回的秒数
GLOW_AMOUNT = 0.08  # 光晕最多亮起这么多（很小，只是「活着」）

KINDS = ("lantern", "fu_sticker")

_GUARD_ERRORS = []  # 被接住的异常


def guard_errors() -> list:
    return list(_GUARD_ERRORS)


def _guarded(min_interval: float = 60.0):
    """包住每个 Qt 回调：出错只记日志（限频），不让异常穿到 C++ 层。"""

    def decorator(fn):
        last = [None]  # 上一次记日志的时刻；None = 还没记过

        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            try:
                return fn(self, *args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                _GUARD_ERRORS.append((fn.__name__, repr(exc)))
                now = time.monotonic()
                if last[0] is None or now - last[0] >= min_interval:
                    last[0] = now
                    # 只记格式化好的文字：攥着异常对象会把栈帧（连带里面的画笔）留到以后才释放
                    log.error(
                        "%s 出错，已忽略（%s 秒内不再重复记录）\n%s",
                        fn.__name__,
                        min_interval,
                        traceback.format_exc(),
                    )
            return None

        return wrapper

    return decorator


def _window_flags():
    """桌宠窗口那一套标志，再加上「鼠标点不到」：装饰不该挡住菜单栏时钟之类的点击。"""
    try:
        flags = platform.pet_window_flags()
    except Exception:  # noqa: BLE001
        log.exception("取窗口标志失败，退回通用的一套")
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    return flags | Qt.WindowTransparentForInput


_REDUCE_CACHE = [0.0, False]  # 上次问系统的时刻、上次的答案


def _reduced_motion() -> bool:
    """系统有没有开「减弱动态效果」。拿不到就按没开算；答案缓存几秒，别每一帧都去问。"""
    now = time.monotonic()
    if now - _REDUCE_CACHE[0] < 5.0:
        return _REDUCE_CACHE[1]
    try:
        value = bool(platform.reduce_motion_enabled())
    except Exception:  # noqa: BLE001
        value = False
    _REDUCE_CACHE[:] = [now, value]
    return value


class DecorWindow(QWidget):
    """屏幕角上的节日小物。同一时间只摆一件。"""

    def __init__(
        self,
        parent=None,
        *,
        reduced_motion: Optional[Callable[[], bool]] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(None, _window_flags())
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._reduced_motion_fn = reduced_motion or _reduced_motion
        self._clock = clock
        self._shift = 0.0  # 测试往前拨的时间
        self._kind: Optional[str] = None
        self._screen_rect = QRect()
        self._focus = False
        self._fu_inverted = False
        self._timer = QTimer(self, interval=SWAY_MS, timeout=self._tick)

    @property
    def kind(self) -> Optional[str]:
        """此刻摆的是哪一件（"lantern" / "fu_sticker"）；没摆是 None。"""
        return self._kind

    @property
    def animating(self) -> bool:
        return self._timer.isActive()

    @property
    def fu_inverted(self) -> bool:
        """福字是不是倒着贴（「福到了」）。"""
        return self._fu_inverted

    @fu_inverted.setter
    def fu_inverted(self, value: bool) -> None:
        self._fu_inverted = bool(value)
        self.update()

    @_guarded()
    def show_decor(self, kind: str, screen_rect: QRect) -> None:
        """摆一件。screen_rect 用「可用区域」（去掉菜单栏、任务栏），小物不会压到它们上面。

        重复摆同一件只更新位置；不认识的 kind 什么都不做。
        """
        if kind not in KINDS or screen_rect is None or screen_rect.width() <= 0:
            return
        self._kind = kind
        self._screen_rect = QRect(screen_rect)
        self._relayout()
        self.show()
        platform.tune_window(self)
        self._sync_timer()
        self.update()

    @_guarded()
    def set_focus(self, on: bool) -> None:
        """专注模式：不摆、不闪，但还挂着。"""
        self._focus = bool(on)
        self._sync_timer()
        self.update()

    @_guarded()
    def hide_decor(self) -> None:
        self._kind = None
        self._timer.stop()
        self.hide()

    def advance_for_test(self, ms: float) -> None:
        """测试用：把时间往前拨 ms 毫秒并走一拍。"""
        self._shift += max(0.0, float(ms)) / 1000.0
        self._tick()

    # ------------------------------------------------------------ 内部
    def _now(self) -> float:
        try:
            return float(self._clock()) + self._shift
        except Exception:  # noqa: BLE001
            return self._shift

    def _still(self) -> bool:
        if self._focus:
            return True
        try:
            return bool(self._reduced_motion_fn())
        except Exception:  # noqa: BLE001
            return False

    def _relayout(self) -> None:
        rect = self._screen_rect
        if self._kind == "lantern":
            # 吊绳的顶就在可用区域的上沿：像是从「天花板」垂下来的
            size = (2 * LANTERN_HALF_W, LANTERN_PAD_TOP + LANTERN_H + LANTERN_PAD_BOTTOM)
            hang_x = rect.right() + 1 - LANTERN_INSET - LANTERN_W // 2
            pos = (hang_x - LANTERN_HALF_W, rect.top() - LANTERN_PAD_TOP)
        else:
            size = (FU_SIZE + 2 * FU_PAD, FU_SIZE + 2 * FU_PAD)
            pos = (rect.left() + FU_INSET - FU_PAD, rect.top() + FU_INSET - FU_PAD)
        self.resize(*size)
        self.move(*pos)

    def _sync_timer(self) -> None:
        if self.isVisible() and self._kind is not None and not self._still():
            self._timer.start()
        else:
            self._timer.stop()

    @_guarded()
    def _tick(self) -> None:
        if self._still() or self._kind is None or not self.isVisible():
            self._timer.stop()
            return
        self.update()

    @_guarded()
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            if self._kind == "lantern":
                now = self._now()
                still = self._still()
                glow = 1.0
                if not still:
                    glow += GLOW_AMOUNT * math.sin(now * math.tau / GLOW_SEC)
                draw_lantern(
                    p,
                    self.width() / 2.0,
                    LANTERN_PAD_TOP,
                    now,
                    0.0 if still else 1.0,
                    glow=glow,
                )
            elif self._kind == "fu_sticker":
                draw_fu(
                    p,
                    self.width() / 2.0,
                    self.height() / 2.0,
                    FU_SIZE,
                    inverted=self._fu_inverted,
                )
        finally:
            # 画到一半出错也要把画笔收掉：留着一个没收的 QPainter 迟早出事
            p.end()

    def showEvent(self, _event) -> None:
        self._sync_timer()

    def hideEvent(self, _event) -> None:
        self._timer.stop()

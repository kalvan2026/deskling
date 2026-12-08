"""一口吃的从你点菜的地方飞到它嘴边（投喂的小动效）。

是一个只有图标的透明小窗口，沿着一条抛物线飞过去（``render.motion.food_arc``），
到了再让它张嘴。桌宠自己那一小块窗口画不到屏幕别处，所以单独开一个小窗口。

- 不挡事：鼠标点得到它下面的东西（点击穿透），也不抢焦点、不进任务栏。
- 不留垃圾：到了、被取消、飞到一半目标没了，都自己收起来。
- 系统开了「减弱动态效果」时根本不会飞（调用方决定），这里不另作判断。

飞行由一个 30 毫秒的定时器驱动，只活零点几秒。
"""

from __future__ import annotations

import contextlib
import logging
import time
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from deskling import platform
from deskling.render.motion import food_arc, food_flight_sec
from deskling.ui.fonts import scaled, ui_font

log = logging.getLogger(__name__)

FLY_SIZE = 44  # 小窗口的边长（逻辑像素，默认字号下）
FLY_FONT_SIZE = 22
STEP_MS = 30
RING = (120, 96, 84)  # 图标底下那一圈淡色（和纪念物往上飘的是同一个颜色）

_live: List[FoodFly] = []  # 还在飞的那几个：桌宠藏起来、程序退出的时候一起收掉


def cancel_all() -> None:
    """把还在飞的都收掉（不通知「到了」）。"""
    for fly in list(_live):
        with contextlib.suppress(RuntimeError):  # 窗口已经跟着程序一起没了
            fly.cancel()
    _live.clear()


def flying() -> int:
    return len(_live)


class FoodFly(QWidget):
    """一个在飞的图标。``start`` 是出手的位置（屏幕坐标），``target`` 每一步问一次
    「它嘴边现在在哪儿」（它可能正走着），``on_land`` 在到嘴边的那一下调一次。"""

    def __init__(
        self,
        emoji: str,
        start: QPoint,
        target: Callable[[], QPoint],
        on_land: Callable[[], None],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(None, platform.pet_window_flags())
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)  # 点得到它下面的东西
        self.setFocusPolicy(Qt.NoFocus)
        size = scaled(FLY_SIZE)
        self.setFixedSize(size, size)
        self._emoji = str(emoji or "")
        self._target = target
        self._on_land = on_land
        self._clock = clock
        self._font = ui_font(FLY_FONT_SIZE, bold=True)
        self._start = (float(start.x()), float(start.y()))
        self._began = clock()
        self._sec = food_flight_sec(_distance(self._start, self._target()))
        self._done = False
        self._timer = QTimer(self, interval=STEP_MS, timeout=self.step)

    # ------------------------------------------------------------ 飞行
    @staticmethod
    def launch(
        emoji: str, start: QPoint, target, on_land, *, clock: Callable[[], float] = time.monotonic
    ) -> Optional[FoodFly]:
        """放手让它飞。出错（比如拿不到目标的位置）就不飞，直接算到了。"""
        try:
            fly = FoodFly(emoji, start, target, on_land, clock=clock)
        except Exception:  # noqa: BLE001
            log.exception("吃的没飞起来")
            on_land()
            return None
        _live.append(fly)
        fly.show()
        platform.tune_window(fly)
        fly._place(0.0)
        fly._timer.start()
        return fly

    def progress(self) -> float:
        """飞到哪了：0 出手，1 到嘴边。"""
        return min(1.0, max(0.0, (self._clock() - self._began) / self._sec))

    def step(self) -> None:
        """定时器每跳一下走一步。到了就收起来、通知一声。"""
        if self._done:
            return
        try:
            t = self.progress()
            if t < 1.0:
                self._place(t)
                return
            self._finish()
            self._on_land()
        except Exception:  # noqa: BLE001 - 不让异常穿到 C++ 层
            log.exception("飞的这一步出错，就当到了")
            self._finish()
            try:
                self._on_land()
            except Exception:  # noqa: BLE001
                log.exception("到了之后也出错")

    def cancel(self) -> None:
        """不飞了，也不算到了。"""
        self._finish()

    # ------------------------------------------------------------ 内部
    def _place(self, t: float) -> None:
        x, y = food_arc(self._start, _xy(self._target()), t)
        half = self.width() / 2.0
        self.move(int(round(x - half)), int(round(y - half)))
        self.setProperty("t", t)
        self.update()

    def _finish(self) -> None:
        self._done = True
        self._timer.stop()
        if self in _live:
            _live.remove(self)
        self.hide()
        self.deleteLater()

    def paintEvent(self, _event) -> None:
        t = min(1.0, max(0.0, float(self.property("t") or 0.0)))
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            # 离手的时候大一点，越飞越小，像真的被抛过来
            grow = 1.0 + 0.25 * (1.0 - t)
            p.translate(self.width() / 2.0, self.height() / 2.0)
            p.scale(grow, grow)
            half = self.width() / 2.0 - 3.0
            p.setPen(QPen(QColor(*RING, 90), 1))
            p.setBrush(QColor(255, 253, 248, 235))
            p.drawEllipse(QRectF(-half, -half, half * 2, half * 2))
            p.setFont(self._font)
            p.setPen(QColor(70, 58, 52))
            p.drawText(QRectF(-half, -half, half * 2, half * 2), Qt.AlignCenter, self._emoji)
        finally:
            p.end()


def _distance(a: Tuple[float, float], b: QPoint) -> float:
    return (abs(b.x() - a[0]) ** 2 + abs(b.y() - a[1]) ** 2) ** 0.5


def _xy(pos) -> Tuple[float, float]:
    """「嘴边在哪儿」给回来的位置，统一成 (x, y)。"""
    if isinstance(pos, QPoint):
        return float(pos.x()), float(pos.y())
    return float(pos[0]), float(pos[1])

"""桌宠脚下冒出来的几个小药丸按钮：剧情里它问你一句话，你点一个答；
元宵猜灯谜的三个答案也是它们。

文案和 id 都由调用方传入（最多三个）。整排压在桌宠窗口的下沿上，点了一个就关掉并发
chosen；摆到点了自己收起来并发 dismissed。

点别的地方不会把它收走：桌宠本来就在你干活的屏幕上，你随手点一下编辑器，
不该等于「不选了」。想好了再点，想不好等它自己收起来。

配色和设置窗口是同一套暖色，常量写在这里，不去 import 设置窗口。
所有跑进 Qt 的回调和公开方法都包了防护：出错只记日志，不带崩主程序。
"""

from __future__ import annotations

import functools
import logging
import math
import time
import traceback
from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QFontMetricsF, QPainter
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from deskling import platform
from deskling.ui.fonts import scaled, set_scaled_style, ui_font

log = logging.getLogger(__name__)

# ---- 配色：和 ui/settings.py 同一套暖色 ----
SURFACE = "#fbf6f0"
FIELD_EDGE = "#e9d8c3"
ACCENT = "#f5a35c"
ACCENT_DEEP = "#e88a3c"
INK = "#463a34"
HOVER_BG = "#fff3e2"
PRESSED_BG = "#ffe8cb"

FONT_SIZE = 13  # pt，和设置窗口的正文一样
PILL_H = 30  # 药丸的高度，圆角正好是高度的一半
PILL_MIN_W = 72
PILL_MAX_W = 150  # 再长的文案就省略
PILL_PAD_X = 18  # 文字左右各留多少
PILL_GAP = 10  # 两个药丸之间
WINDOW_MARGIN = 6  # 药丸到窗口边的透明留白
SCREEN_GAP = 4  # 窗口离屏幕边至少这么远
SHADOW_ALPHAS = (18, 12, 7)  # 药丸底下的落影：由大到小的三圈，和输入框胶囊同一个画法
FADE_MS = 150  # 淡入多久（减弱动态时不做）
FADE_STEP_MS = 16
MAX_OPTIONS = 3  # 剧情的选项是两个；灯谜是三选一


def _style() -> str:
    """药丸的样式表。每次现算：高度和留白跟着界面字号那一档走。"""
    h = scaled(PILL_H)
    return f"""
QPushButton {{
    background: {SURFACE};
    color: {INK};
    border: 1px solid {FIELD_EDGE};
    border-radius: {h // 2}px;
    padding: 0 {scaled(PILL_PAD_X)}px;
    min-height: {h - 2}px;
    max-height: {h - 2}px;
}}
QPushButton:hover {{
    background: {HOVER_BG};
    border: 1px solid {ACCENT};
}}
QPushButton:pressed {{
    background: {PRESSED_BG};
    border: 1px solid {ACCENT_DEEP};
}}
"""


_GUARD_ERRORS: List[Tuple[str, str]] = []  # 被接住的异常


def guard_errors() -> List[Tuple[str, str]]:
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
    """桌宠窗口那一套标志（要能点，所以不加鼠标穿透）。平台差异由平台层给。"""
    try:
        return platform.pet_window_flags()
    except Exception:  # noqa: BLE001
        log.exception("取窗口标志失败，退回通用的一套")
        return Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint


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


class ChoiceBubble(QWidget):
    """压在桌宠窗口下沿的一排药丸按钮。一次 offer 一组，点完就关。"""

    chosen = Signal(str)  # 点了哪个：那个选项的 id
    dismissed = Signal()  # 摆到点了，你一直没选

    def __init__(
        self,
        parent=None,
        *,
        timeout_sec: float = 45.0,
        reduced_motion: Optional[Callable[[], bool]] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(None, _window_flags())
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._anchor: Optional[QPoint] = None
        self._screen_rect: Optional[QRect] = None
        self._reduced_motion_fn = reduced_motion or _reduced_motion
        self._clock = clock
        self._shift = 0.0  # 测试往前拨的时间
        self._timeout_sec = max(1.0, float(timeout_sec))
        self._ids: List[str] = []
        self._texts: List[str] = []
        self._offered = False
        self._until = 0.0
        self._opacity = 1.0

        layout = QHBoxLayout(self)
        layout.setContentsMargins(WINDOW_MARGIN, WINDOW_MARGIN, WINDOW_MARGIN, WINDOW_MARGIN)
        layout.setSpacing(PILL_GAP)
        self._buttons: List[QPushButton] = []
        for index in range(MAX_OPTIONS):
            button = QPushButton(self)
            button.setFont(ui_font(FONT_SIZE))
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda _checked=False, i=index: self._choose(i))
            button.setVisible(False)
            layout.addWidget(button)
            self._buttons.append(button)
        self._restyle()

        self._timeout_timer = QTimer(self, singleShot=True, timeout=self._on_timeout)
        self._fade = QTimer(self, interval=FADE_STEP_MS, timeout=self._fade_step)

    # ------------------------------------------------------------ 对外
    @property
    def showing(self) -> bool:
        return self._offered and self.isVisible()

    @property
    def option_ids(self) -> Tuple[str, ...]:
        """这一组选项的 id，按从左到右的顺序。"""
        return tuple(self._ids)

    @property
    def option_texts(self) -> Tuple[str, ...]:
        """这一组选项的文案（没省略过的原文）。"""
        return tuple(self._texts)

    @property
    def buttons(self) -> Tuple[QPushButton, ...]:
        """此刻露出来的按钮，从左到右。"""
        return tuple(b for b in self._buttons if not b.isHidden())

    def remaining_sec(self) -> float:
        """还有几秒超时；没在显示是 0。"""
        if not self._offered:
            return 0.0
        return max(0.0, self._until - self._now())

    @_guarded()
    def offer(
        self, anchor: QPoint, options: Sequence[Tuple[str, str]], *, screen_rect: QRect = None
    ) -> None:
        """冒出一组选项。options 是 (id, 文案) 的序列，最多用前 ``MAX_OPTIONS`` 个。

        anchor 是桌宠窗口底边中点的全局坐标：整排药丸水平居中在它上面，
        高度的中线压在它上面（所以会和桌宠的下半身重叠一点）。
        给了 screen_rect 就不伸出屏幕。
        """
        pairs = [(str(i), str(t)) for i, t in list(options or [])[:MAX_OPTIONS]]
        self._close()  # 上一组还没处理完：安静地撤掉
        if not pairs or anchor is None:
            return
        self._ids = [i for i, _ in pairs]
        self._texts = [t for _, t in pairs]

        self._anchor, self._screen_rect = QPoint(anchor), screen_rect
        self._layout(pairs, screen_rect)
        self._offered = True
        self._until = self._now() + self._timeout_sec
        self._timeout_timer.start(int(self._timeout_sec * 1000))
        self._start_fade()
        self.show()
        platform.tune_window(self)
        self.raise_()
        self.setWindowOpacity(self._opacity)

    def _layout(self, pairs: Sequence[Tuple[str, str]], screen_rect: Optional[QRect]) -> None:
        """按现在这一档字号把药丸排一排、量出窗口大小、挪到位。"""
        pill_h = scaled(PILL_H)
        font = self._buttons[0].font()
        fm = QFontMetrics(font)
        # 最宽的一句按真宽度往上取整。四舍五入有时比真宽度窄不到一个像素，而下面省略的判断
        # 一点不让：真宽度 72.16 的「I think so」就被掐成了「I think …」
        exact = QFontMetricsF(font)
        widest = math.ceil(max(exact.horizontalAdvance(t) for _, t in pairs))
        w = min(scaled(PILL_MAX_W), max(scaled(PILL_MIN_W), widest + 2 * scaled(PILL_PAD_X) + 2))
        room = w - 2 * scaled(PILL_PAD_X) - 2
        for index, button in enumerate(self._buttons):
            if index >= len(pairs):
                button.setVisible(False)
                continue
            button.setText(fm.elidedText(pairs[index][1], Qt.ElideRight, room))
            button.setFixedSize(w, pill_h)
            button.setVisible(True)

        win_w = len(pairs) * w + (len(pairs) - 1) * PILL_GAP + 2 * WINDOW_MARGIN
        win_h = pill_h + 2 * WINDOW_MARGIN
        anchor = self._anchor if self._anchor is not None else QPoint(0, 0)
        x = anchor.x() - win_w // 2
        y = anchor.y() - win_h // 2
        if screen_rect is not None and screen_rect.isValid():
            x = min(
                max(x, screen_rect.left() + SCREEN_GAP),
                screen_rect.right() + 1 - SCREEN_GAP - win_w,
            )
            y = min(
                max(y, screen_rect.top() + SCREEN_GAP),
                screen_rect.bottom() + 1 - SCREEN_GAP - win_h,
            )
        self.setFixedSize(win_w, win_h)
        self.move(x, y)

    def _restyle(self) -> None:
        set_scaled_style(self, _style())
        for button in self._buttons:
            button.setFont(ui_font(FONT_SIZE))

    def restyle(self) -> None:
        """界面字号刚换了一档：药丸的高度、字和留白跟着变。正摆着的那一组原地重排，
        该等到什么时候还等到什么时候（不因为你换了字号就多等你一会儿）。"""
        self._restyle()
        if self._offered and self._ids:
            self._layout(list(zip(self._ids, self._texts)), self._screen_rect)
        self.update()

    @_guarded()
    def cancel(self) -> None:
        """立刻收起，不发任何信号。"""
        self._close()

    def advance_for_test(self, ms: float) -> None:
        """测试用：把时间往前拨 ms 毫秒，顺带查超时、把淡入走到位。"""
        ms = max(0.0, float(ms))
        self._shift += ms / 1000.0
        self._on_timeout()
        for _ in range(min(200, int(ms // FADE_STEP_MS))):  # 每 16 毫秒走一步
            if not self._fade.isActive():
                break
            self._fade_step()

    # ------------------------------------------------------------ 内部
    def _now(self) -> float:
        try:
            return float(self._clock()) + self._shift
        except Exception:  # noqa: BLE001
            return self._shift

    def _reduced(self) -> bool:
        try:
            return bool(self._reduced_motion_fn())
        except Exception:  # noqa: BLE001
            return False

    def _start_fade(self) -> None:
        self._fade.stop()
        if self._reduced():
            self._opacity = 1.0
            return
        self._opacity = 0.0
        self._fade.start()

    @_guarded()
    def _fade_step(self) -> None:
        self._opacity = min(1.0, self._opacity + FADE_STEP_MS / FADE_MS)
        self.setWindowOpacity(self._opacity)
        if self._opacity >= 1.0:
            self._fade.stop()

    def _choose(self, index: int) -> None:
        if not self._offered or index >= len(self._ids):
            return
        choice = self._ids[index]
        self._close()
        self.chosen.emit(choice)

    @_guarded()
    def _on_timeout(self) -> None:
        if not self._offered:
            return
        remaining = self._until - self._now()
        if remaining > 0.0:
            # 定时器和时钟对不上（测试拨过时间，或者系统休眠刚醒）：按剩余时间再等
            self._timeout_timer.start(max(1, int(remaining * 1000)))
            return
        self._close()
        self.dismissed.emit()

    def _close(self) -> None:
        self._offered = False
        self._ids = []
        self._texts = []
        self._timeout_timer.stop()
        self._fade.stop()
        self.hide()
        self._opacity = 1.0
        self.setWindowOpacity(1.0)

    @_guarded()
    def paintEvent(self, _event) -> None:
        """药丸底下一圈手画的柔和落影：无边框窗口没有系统投影，浅色壁纸上靠它把药丸托起来。"""
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(Qt.NoPen)
            for button in self._buttons:
                if button.isHidden():
                    continue
                rect = QRectF(button.geometry())
                for i, alpha in enumerate(SHADOW_ALPHAS):
                    spread = (len(SHADOW_ALPHAS) - i) * 2.5
                    shadow = rect.adjusted(
                        spread / 2, spread / 2 + 1.5, -spread / 2, spread / 2 + 1.5
                    )
                    p.setBrush(QColor(0, 0, 0, alpha))
                    p.drawRoundedRect(shadow, scaled(PILL_H) / 2, scaled(PILL_H) / 2)
        finally:
            # 画到一半出错也要把画笔收掉：留着一个没收的 QPainter 迟早出事
            p.end()

    def hideEvent(self, _event) -> None:
        # 被别的方式藏起来了（比如主程序退出）：把定时器收干净，不发信号
        self._offered = False
        self._timeout_timer.stop()
        self._fade.stop()

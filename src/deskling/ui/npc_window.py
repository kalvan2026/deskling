"""配角「慢慢」的窗口：一只蜗牛邮递员从屏幕左边慢慢爬进来，说句话，再退回去。

它是一个独立的小窗口（无边框、透明、置顶、鼠标点不到），不挂在桌宠窗口下面。
什么时候上场、说什么由 behavior/sim.py 决定，台词由调用方传入；这里只管画面上的事：
从哪儿滑进来、停在哪儿、头顶的气泡、怎么退场。

所有会跑进 Qt 的回调（绘制、定时器、show/hide）和公开方法都包了一层防护：
出错只记日志，不让异常穿到 C++ 层把主程序带崩。
"""

from __future__ import annotations

import functools
import logging
import time
import traceback
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from deskling import platform
from deskling.render.decor import SNAIL_H, SNAIL_W, draw_snail
from deskling.render.motion import BUBBLE_IN_SEC, BUBBLE_OUT_SEC, bubble_transform
from deskling.render.speech import (
    BUBBLE_BG,
    BUBBLE_BORDER,
    BUBBLE_MAX_LINES,
    BUBBLE_MAX_W,
    BUBBLE_PAD_X,
    BUBBLE_PAD_Y,
    BUBBLE_TAIL_H,
    BUBBLE_TEXT,
    bubble_path,
    fit_bubble_text,
    wrap_text,
)
from deskling.ui.fonts import BUBBLE_FONT_SIZE, ui_font

log = logging.getLogger(__name__)

MARGIN = 8  # 蜗牛四周留白
SX = MARGIN + SNAIL_W // 2  # 蜗牛的水平中心在窗口里的位置
TOP_SPACE = 86  # 头顶上方留给气泡的高度：够放三行字加小尾巴
FEET_Y = TOP_SPACE + SNAIL_H  # 脚底在窗口里的纵坐标
WINDOW_H = FEET_Y + 6  # 脚下的影子再往下占几个像素
BASE_W = MARGIN * 2 + SNAIL_W + 10  # 没有气泡时的窗口宽度（触角和叼着的信会伸出去一点）
HEAD_TOP = TOP_SPACE  # 蜗牛头顶在窗口里的纵坐标
TAIL_X = SX + 16  # 气泡小尾巴指着的地方（帽子顶上）
BUBBLE_EDGE = 6  # 气泡左缘最少留的边：左边放不下时贴到这么多，别伸出屏幕

ENTER_SEC = 1.6  # 从屏幕外滑进来要多久
LEAVE_SEC = 1.0  # 滑出去要多久
SLIDE_MS = 40  # 滑动时每拍 40 毫秒
IDLE_MS = 80  # 站着轻轻摆时的拍长
FADE_MS = 40  # 气泡淡入淡出时的拍长
GAIT_MOVE_SEC = 1.1  # 爬行时身体伸缩一个来回的秒数
GAIT_IDLE_SEC = 4.0  # 站着不动时的「呼吸」，很慢
_OFFSCREEN = SX + 44  # 窗口左上角放到屏幕左沿外这么远，整只蜗牛都在屏幕外

_GUARD_ERRORS: List[Tuple[str, str]] = []  # 被接住的异常（测试据此判断有没有出错）


def guard_errors() -> List[Tuple[str, str]]:
    return list(_GUARD_ERRORS)


_REDUCE_CACHE = [0.0, False]  # 上次问系统的时刻、上次的答案


def _system_reduced_motion() -> bool:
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


def _guarded(min_interval: float = 60.0):
    """包住每个 Qt 回调：出错只记日志（限频），不让异常穿到 C++ 层。"""

    def decorator(fn):
        last = [None]  # 上一次记日志的时刻；None = 还没记过

        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            try:
                return fn(self, *args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - 宁可少画一帧，也不能带崩主程序
                _GUARD_ERRORS.append((fn.__name__, repr(exc)))
                now = time.monotonic()
                # 不能拿「时刻够大」当条件：单调时钟在刚开机时、在某些沙箱里都很小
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
    """桌宠窗口那一套标志，再加上「鼠标点不到」：配角只是画面，不该抢走点击。

    平台差异（macOS 用 Window、别的系统用 Tool）由平台层给，这里不写死。
    """
    try:
        flags = platform.pet_window_flags()
    except Exception:  # noqa: BLE001 - 拿不到就用最通用的一套
        log.exception("取窗口标志失败，退回通用的一套")
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    return flags | Qt.WindowTransparentForInput


def _scale_about(p: QPainter, px: float, py: float, scale: float) -> None:
    """让画笔以 (px, py) 为轴缩放。scale 是 1.0 时什么都不做——画出来的和没有动画时一模一样。"""
    if scale == 1.0:
        return
    p.translate(px, py)
    p.scale(scale, scale)
    p.translate(-px, -py)


class NpcWindow(QWidget):
    """蜗牛邮递员「慢慢」的窗口。用法：enter() → 等 entered → say() → leave()。"""

    entered = Signal()  # 滑到位了（减弱动态时在 enter() 里就发）

    def __init__(
        self,
        parent=None,
        *,
        reduced_motion: Optional[Callable[[], bool]] = None,
        clock: Callable[[], float] = time.monotonic,
        carrying: Optional[str] = None,
    ) -> None:
        super().__init__(None, _window_flags())
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        if reduced_motion is None:
            reduced_motion = _system_reduced_motion
        self._reduced_motion = reduced_motion
        self._clock = clock
        self._shift = 0.0  # 测试往前拨的时间
        self._state = "off"  # off → entering → on → leaving → off
        self._screen_rect = QRect()
        self._rest = QPoint(0, 0)  # 停下来时窗口左上角的全局坐标
        self._from_x = 0
        self._enter_dur = ENTER_SEC
        self._t0 = 0.0  # 这一段滑动开始的时刻
        self._phase0, self._phase_t0 = 0.0, 0.0  # 步态相位的锚点：换步速时接得上
        self._sway = True  # 站着的时候身体摆不摆（专注模式关掉）
        self._carrying = carrying if carrying in ("letter", None) else None
        self._bubble: Optional[tuple] = None
        self._bubble_font = ui_font(BUBBLE_FONT_SIZE)
        self._bubble_since = 0.0
        self._bubble_until = 0.0  # 已经把淡出的那 140 毫秒算进去了
        self._queued: Optional[str] = None  # 还在滑进来时收到的台词，到位再说
        self._timer = QTimer(self, interval=SLIDE_MS, timeout=self._tick)
        self._hold = QTimer(self, singleShot=True, timeout=self._tick)
        self.resize(BASE_W, WINDOW_H)

    # ------------------------------------------------------------ 上场、下场
    @property
    def on_stage(self) -> bool:
        """在场或正在进场（还没开始退场）。"""
        return self._state in ("entering", "on")

    @property
    def animating(self) -> bool:
        """此刻有没有定时器在跑。藏着的时候永远是 False。"""
        return self._timer.isActive() or self._hold.isActive()

    @property
    def carrying(self) -> Optional[str]:
        """嘴里叼着什么："letter" 是一封信，None 是什么都不叼。"""
        return self._carrying

    @carrying.setter
    def carrying(self, value: Optional[str]) -> None:
        self._carrying = value if value in ("letter", None) else None
        self.update()

    @property
    def bubble_text(self) -> str:
        """此刻气泡里的字（经过三行截断的）；没有气泡时是空串。"""
        if self._bubble is not None and self._now() < self._bubble_until:
            return self._bubble[0]
        return ""

    @property
    def bubble_showing(self) -> bool:
        return bool(self.bubble_text)

    def feet_pos(self) -> QPoint:
        """脚底的全局坐标（桌宠想「看向」它的时候用）。"""
        return QPoint(self.x() + SX, self.y() + FEET_Y)

    @_guarded()
    def enter(self, screen_rect: QRect, ground_y: int) -> None:
        """从屏幕左缘外滑进来，停在 screen_rect 左边往里几个像素、脚底在 ground_y 上。"""
        if screen_rect is None or screen_rect.width() <= 0:
            return
        rect = QRect(screen_rect)
        ground_y = int(ground_y)
        self._screen_rect = rect
        # 窗口左缘贴着屏幕左沿：蜗牛的左边离它的中心 33 像素左右，正好落在屏幕左沿往里 7~8 像素
        self._rest = QPoint(rect.left(), ground_y - FEET_Y)
        self._bubble = None
        self._relayout()
        now = self._now()
        if self.isVisible() and self._state in ("entering", "on"):
            # 已经在台上（比如屏幕大小变了）：只对齐位置，不再滑一遍
            self.move(self._rest)
            self.update()
            return

        off_x = rect.left() - _OFFSCREEN  # 整只蜗牛都在屏幕外
        if self._state == "leaving" and self.isVisible():
            # 退到一半又叫它回来：从现在的位置接着往回走，不要先闪到屏幕外
            self._from_x = min(self.x(), self._rest.x() - 1)
        else:
            self._from_x = off_x
        span = float(self._rest.x() - off_x)
        self._enter_dur = ENTER_SEC
        if span > 0.0:
            part = min(1.0, max(0.25, (self._rest.x() - self._from_x) / span))
            self._enter_dur = ENTER_SEC * part
        self._reanchor(now)
        self._t0 = now
        if self._reduced():
            self._state = "on"
            self.move(self._rest)
            self.show()
            platform.tune_window(self)
            self._arrive()
            return
        self._state = "entering"
        self.move(self._from_x, self._rest.y())
        self.show()
        platform.tune_window(self)
        self._sync_timer()
        self.update()

    @_guarded()
    def say(self, text: str) -> None:
        """头顶冒一个小气泡，说 max(1.6, 0.16 × 字数 + 1.2) 秒后自己消失。

        气泡最多三行，放不下的截掉加省略号；整条气泡都落在屏幕里。
        还在往里滑的时候收到的台词先记着，到位再说。
        """
        text = str(text or "").strip()
        if not text or self._state in ("off", "leaving"):
            return
        if self._state == "entering":
            self._queued = text
            return
        now = self._now()
        fm = QFontMetrics(self._bubble_font)
        # 气泡最右只能到屏幕右沿往里一点；算的是文字区的宽度。窗口左缘放不下时
        # 会贴到 BUBBLE_EDGE，这一截也得留在预算里，不然文字撑满时窗口会伸出屏幕
        room = self._screen_rect.right() + 1 - self.x() - MARGIN - BUBBLE_PAD_X - BUBBLE_EDGE
        max_w = max(80, min(BUBBLE_MAX_W, room))
        fitted = fit_bubble_text(fm, text, max_w, BUBBLE_MAX_LINES)
        rect, flags = wrap_text(fm, fitted, max_w)
        bw = rect.width() + BUBBLE_PAD_X
        bh = rect.height() + BUBBLE_PAD_Y
        by = max(6, HEAD_TOP - 2 - BUBBLE_TAIL_H - bh)
        bx = max(BUBBLE_EDGE, TAIL_X - bw // 2)  # 左边放不下就往右挪，别伸出屏幕
        self._bubble = (fitted, bx, by, bw, bh, flags)
        self._bubble_since = now
        extra = 0.0 if self._reduced() else BUBBLE_OUT_SEC
        self._bubble_until = now + max(1.6, 0.16 * len(text) + 1.2) + extra
        self._relayout()
        self._sync_timer()
        self.update()

    @_guarded()
    def leave(self) -> None:
        """往左滑出去，滑完自己藏起来。"""
        if self._state in ("off", "leaving"):
            return
        now = self._now()
        self._reanchor(now)
        self._bubble = None
        self._queued = None
        self._relayout()
        if self._reduced() or not self.isVisible():
            self._finish_leave()
            return
        self._state = "leaving"
        self._t0 = now
        self._sync_timer()
        self.update()

    @_guarded()
    def hide_now(self) -> None:
        """不等动画，立刻藏起来（台词也一起清掉）。"""
        self._finish_leave()

    @_guarded()
    def set_sway(self, enabled: bool) -> None:
        """专注模式关掉：站着的时候身体不摆。"""
        self._sway = bool(enabled)
        self._sync_timer()
        self.update()

    def advance_for_test(self, ms: float) -> None:
        """测试用：把时间往前拨 ms 毫秒并走一拍。注入的时钟和默认的单调时钟都管用。"""
        self._shift += max(0.0, float(ms)) / 1000.0
        self._tick()

    # ------------------------------------------------------------ 内部
    def _now(self) -> float:
        try:
            return float(self._clock()) + self._shift
        except Exception:  # noqa: BLE001 - 时钟坏了也不能带崩绘制
            return self._shift

    def _reduced(self) -> bool:
        try:
            return bool(self._reduced_motion())
        except Exception:  # noqa: BLE001
            return False

    def _arrive(self) -> None:
        now = self._now()
        self._reanchor(now)
        self._state = "on"
        self.move(self._rest)
        queued, self._queued = self._queued, None
        if queued:
            self.say(queued)
        self._sync_timer()
        self.update()
        self.entered.emit()

    def _finish_leave(self) -> None:
        self._state = "off"
        self._bubble = None
        self._queued = None
        self._timer.stop()
        self._hold.stop()
        self.hide()
        self._relayout()

    def _relayout(self) -> None:
        """窗口宽度跟着气泡走：左缘和蜗牛的位置都不动，只往右让出地方。"""
        w = BASE_W
        if self._bubble is not None:
            w = max(w, self._bubble[1] + self._bubble[3] + MARGIN)
        if self.width() != w or self.height() != WINDOW_H:
            self.resize(w, WINDOW_H)

    def _sync_timer(self) -> None:
        """只在真有东西要动的时候才让定时器跑：藏着、站着不摆、气泡稳住时都不空转。"""
        now = self._now()
        if self._state in ("entering", "leaving"):
            self._hold.stop()
            self._timer.start(SLIDE_MS)
            return
        idle = self._state == "on" and self._sway and not self._reduced()
        bubble = self._bubble is not None and now < self._bubble_until
        if not bubble:
            self._hold.stop()
            if idle:
                self._timer.start(IDLE_MS)
            else:
                self._timer.stop()
            return
        elapsed, remaining = now - self._bubble_since, self._bubble_until - now
        fading = not self._reduced() and (elapsed < BUBBLE_IN_SEC or remaining < BUBBLE_OUT_SEC)
        if fading:
            self._hold.stop()
            self._timer.start(FADE_MS)
            return
        if idle:
            self._timer.start(IDLE_MS)
        else:
            self._timer.stop()
        wait = remaining - (0.0 if self._reduced() else BUBBLE_OUT_SEC)
        self._hold.start(max(1, int(round(wait * 1000.0))))

    @_guarded()
    def _tick(self) -> None:
        now = self._now()
        if self._state == "entering":
            t = (now - self._t0) / self._enter_dur
            if t >= 1.0:
                self._arrive()
            else:
                self.move(self._slide_x(self._from_x, t), self._rest.y())
        elif self._state == "leaving":
            t = (now - self._t0) / LEAVE_SEC
            if t >= 1.0:
                self._finish_leave()
            else:
                self.move(self._slide_x(self._rest.x() - _OFFSCREEN, 1.0 - t), self._rest.y())
        if self._bubble is not None and now >= self._bubble_until:
            self._bubble = None
            self._relayout()
        self._sync_timer()
        self.update()

    def _slide_x(self, from_x: int, t: float) -> int:
        """从 from_x 滑到停下位置。慢起慢收、中间匀速——蜗牛是爬进来的，不是冲进来的。"""
        t = min(1.0, max(0.0, t))
        p = t * t * (3.0 - 2.0 * t)
        return int(round(from_x + (self._rest.x() - from_x) * p))

    def _reanchor(self, now: float) -> None:
        """换步速之前先把当前相位记下来，身体才不会突然跳一下。"""
        self._phase0 = self._phase(now)
        self._phase_t0 = now

    def _phase(self, now: float) -> float:
        """步态相位 0~1：爬的时候伸缩得快，站着只是慢慢「呼吸」，专注时不摆。"""
        if self._reduced() or (self._state == "on" and not self._sway):
            return 0.0
        period = GAIT_IDLE_SEC if self._state == "on" else GAIT_MOVE_SEC
        return (self._phase0 + (now - self._phase_t0) / period) % 1.0

    @_guarded()
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            now = self._now()
            # 脚下一点淡影：设计规范里唯一允许的阴影
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(72, 54, 40, 38))
            p.drawEllipse(QPointF(SX - 3.0, FEET_Y + 2.0), 30.0, 2.8)
            draw_snail(p, SX, FEET_Y, self._phase(now), carrying=self._carrying)

            # 气泡：长出来、收回去，不是闪现
            bubble = self._bubble
            if bubble is not None and now < self._bubble_until:
                text, bx, by, bw, bh, flags = bubble
                opacity, scale, rise = bubble_transform(
                    now - self._bubble_since,
                    self._bubble_until - now,
                    reduced_motion=self._reduced(),
                )
                p.save()
                p.setOpacity(opacity)
                _scale_about(p, TAIL_X, HEAD_TOP, scale)
                if rise:
                    p.translate(0.0, rise)
                p.setFont(self._bubble_font)
                p.setPen(QPen(QColor(*BUBBLE_BORDER), 1.4))
                p.setBrush(QColor(*BUBBLE_BG))
                p.drawPath(bubble_path(bx, by, bw, bh, TAIL_X))
                p.setPen(QColor(*BUBBLE_TEXT))
                p.drawText(QRectF(bx, by, bw, bh), Qt.AlignCenter | flags, text)
                p.restore()
        finally:
            # 画到一半出错也要把画笔收掉：留着一个没收的 QPainter 迟早出事
            p.end()

    def hideEvent(self, _event) -> None:
        self._timer.stop()
        self._hold.stop()

"""桌宠窗口：把 PetSim 画到桌面上，把鼠标输入翻译给 sim。

窗口只管「怎么画、怎么收输入」，不管行为规则。想加一种互动：在 sim 里加
方法，然后在这里（或 menu.py）接一个入口。
"""

import functools
import logging
import time
from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QDialog, QTextEdit, QVBoxLayout, QWidget

from deskling import platform
from deskling.ai.chat import Conversation
from deskling.audio.player import SoundPlayer
from deskling.behavior.sim import Bounds, PetSim
from deskling.core import i18n
from deskling.layout import (
    FEET_IN_WINDOW,
    FEET_LIFT,
    PAD,
    PIVOT_Y,
    SW,
    WINDOW_H,
)
from deskling.render.particles import heart_path
from deskling.render.speech import draw_bubble, draw_floats, float_color
from deskling.render.sprites import sprites
from deskling.ui.chat_panel import ChatPanel
from deskling.ui.fonts import BUBBLE_FONT_SIZE, FLOAT_FONT_SIZE, ui_font
from deskling.ui.menu import PetMenuBuilder
from deskling.ui.upkeep import Upkeep

log = logging.getLogger(__name__)

HEART_FILL = (255, 100, 130)
HEART_STROKE = (210, 60, 90)
BLINK_STATES = ("idle", "walk")


_GUARD_ERRORS = []  # 被接住的异常（冒烟测试据此判断失败）


def guard_errors() -> list:
    return list(_GUARD_ERRORS)


def _guarded(min_interval: float = 60.0):
    """包住每个动画拍都会走的 Qt 回调：出错只记日志（限频），不让异常穿到 C++ 层。"""

    def decorator(fn):
        last = [None]  # 上一次记日志的时刻；None = 还没记过

        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            try:
                return fn(self, *args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                _GUARD_ERRORS.append((fn.__name__, repr(exc)))
                now = time.monotonic()
                # 不能拿「时刻够大」当条件：单调时钟在刚开机时、在某些沙箱里都很小
                if last[0] is None or now - last[0] >= min_interval:
                    last[0] = now
                    log.exception(
                        "%s 出错，已忽略（%d 秒内不再重复记录）",
                        fn.__name__,
                        min_interval,
                    )
            return None

        return wrapper

    return decorator


class PetWindow(QWidget):
    DRAG_THRESHOLD = 6  # 鼠标移动超过这么多像素才算拖拽，否则算点击

    def __init__(
        self,
        sim: PetSim,
        player: SoundPlayer,
        *,
        idle_fn: Callable[[], float] = platform.idle_seconds,
        persist: Optional[Callable[[], None]] = None,
        conversation: Optional[Conversation] = None,
        upkeep: Optional[Upkeep] = None,
        open_settings: Optional[Callable[[], None]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__(None, platform.pet_window_flags())
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(SW + PAD * 2, WINDOW_H)

        self.sim = sim
        self.player = player
        self.conversation = conversation
        self.upkeep = upkeep
        self.open_settings = open_settings
        self._idle_fn = idle_fn
        self._persist = persist
        self._clock = clock
        self._bubble_font = ui_font(BUBBLE_FONT_SIZE)
        self._float_font = ui_font(FLOAT_FONT_SIZE, bold=True)

        self.bubble: Optional[str] = None
        self.bubble_until = 0.0
        # 只记 AI 的回答：自言自语、系统提示不算，「上一句回答」永远指它。
        # 气泡只显示前三行，全文从这里复制、查看。
        self._last_reply = ""
        self._reply_dialog: Optional[QDialog] = None
        self._chat_hint_shown = False  # 第一次打开聊天框时教一句指令，只教一次
        self._pressed = False
        self._dragging = False
        self._press_pos = QPoint()
        self._grab_dx = 0
        self._grab_dy = 0

        self.chat: Optional[ChatPanel] = None
        if conversation is not None:
            conversation.on_reply = self._on_reply
            conversation.on_fail = self._on_fail
            self.chat = ChatPanel(self._send_chat)

        self.anim_timer = QTimer(self, interval=sim.ANIM_MS, timeout=self.tick)

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        """显示窗口、开始动画、做平台调校。"""
        self.anim_timer.start()
        self.show()
        platform.tune_window(self)

    def stop(self) -> None:
        self.anim_timer.stop()
        if self.chat is not None:
            self.chat.close()

    def set_hidden(self, hidden: bool) -> None:
        """藏起来：不画也不走，但托盘里还在。再显示时从停下的地方接着来。"""
        if hidden:
            self.stop()
            self.hide()
        else:
            self.start()

    def screen_rect(self) -> QRect:
        """桌宠活动的屏幕范围（主屏幕的可用区域）。"""
        screen = QApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else QRect(0, 0, 800, 600)

    # ------------------------------------------------------------ PetSink
    def say(self, text: str) -> None:
        self.bubble = text
        self.bubble_until = self._clock() + max(1.6, 0.16 * len(text) + 1.2)
        self.update()

    def call(self) -> None:
        self.player.play(self.sim.character_id)

    # ------------------------------------------------------------ 坐标
    @staticmethod
    def _window_pos_for_feet(x: int, y: int):
        return x - PAD - SW // 2, y - FEET_IN_WINDOW - FEET_LIFT

    # ------------------------------------------------------------ 主循环
    @_guarded()
    def tick(self) -> None:
        now = self._clock()
        self.sim.step(now, Bounds.from_rect(self.screen_rect()), self._idle_fn)
        if self.anim_timer.interval() != self.sim.anim_ms:
            self.anim_timer.setInterval(self.sim.anim_ms)
        if self.upkeep is not None:
            self.upkeep.tick(now)
        self.move(*self._window_pos_for_feet(self.sim.x, self.sim.y))
        self._place_chat()
        self.update()

    # ------------------------------------------------------------ 画面
    @_guarded()
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        now = self._clock()
        sim = self.sim
        flipped = sim.flip

        visual_state = sim.state
        if visual_state in BLINK_STATES and now < sim.blink_until:
            visual_state = "blink"
        pool = sprites().frames(sim.character_id, sim.variant, visual_state, flipped)
        if pool:
            # 画布顶画在 FEET_IN_WINDOW - PIVOT_Y：脚底正好落在窗口内 FEET_IN_WINDOW 处
            p.drawPixmap(PAD, FEET_IN_WINDOW - PIVOT_Y, pool[sim.frame_i % len(pool)])

        # 睡觉 Zzz / 跳舞音符
        glyph, color = float_color(sim.state)
        if glyph:
            draw_floats(p, glyph, color, now, self._float_font)

        # 气泡
        if self.bubble and now < self.bubble_until:
            draw_bubble(p, self.bubble, PAD + SW // 2, self.width(), self._bubble_font)
        elif self.bubble:
            self.bubble = None

        # 爱心
        for h in sim.hearts:
            alpha = h.alpha()
            p.setPen(QPen(QColor(*HEART_STROKE[:3], int(200 * alpha)), 1))
            p.setBrush(QColor(*HEART_FILL[:3], int(220 * alpha)))
            p.drawPath(heart_path(h.x, h.y, h.size))
        p.end()

    # ------------------------------------------------------------ 聊天
    def toggle_chat(self) -> None:
        if self.chat.isVisible():
            self.chat.close()
        else:
            first_time = not self._chat_hint_shown
            self._chat_hint_shown = True
            self.chat.show()
            self.chat.raise_()
            self.chat.activateWindow()
            self.chat.setFocus()
            self._place_chat()
            if first_time:
                # 第一次打开输入框，教一句指令怎么说（14 字内，说具体的事）
                self.say(i18n.tr("chat_hint"))

    def _place_chat(self) -> None:
        if self.chat is not None and self.chat.isVisible():
            self.chat.place_above(self.x(), max(0, self.y() - self.chat.height() - 6))

    def _send_chat(self, text: str) -> None:
        if not self.conversation.ask(text):
            return
        self.say(i18n.tr("chat_thinking"))
        self.chat.begin_send()

    def _on_reply(self, say: str, action: str) -> None:
        self.chat.end_send()
        self.chat.clear()
        self._last_reply = say  # 只有 AI 真正答话才更新；中间的自言自语不碰它
        self.say(say)
        # AI 的回复就是台词。执行动作时不再叠一句内置的，不然会立刻把回复盖掉
        self.sim.command(action, cursor_x=QCursor.pos().x(), announce=False)

    def _on_fail(self, message: str) -> None:
        self.chat.end_send()
        self.say(message)

    # ------------------------------------------------------------ 菜单
    def _change(self, change: Callable[[], None]) -> None:
        change()
        if self._persist is not None:
            self._persist()

    def _open_menu(self, global_pos: QPoint) -> None:
        builder = PetMenuBuilder(
            set_character=lambda cid: self._change(lambda: self.sim.set_character(cid)),
            set_variant=lambda vid: self._change(lambda: self.sim.set_variant(vid)),
            toggle_chat=self.toggle_chat,
            chat_enabled=self.conversation is not None,
            copy_reply=self._copy_last_reply,
            show_reply=self._show_last_reply,
            reply_available=bool(self._last_reply),
            set_muted=lambda muted: self._change(lambda: self.sim.set_muted(muted)),
            speak_random=self.sim.speak_random,
            sleep=self.sim.manual_sleep,
            walk=self.sim.start_walk,
            dance=lambda: self.sim.command("dance"),
            quit_app=QApplication.instance().quit,
            open_settings=self.open_settings,
        )
        menu = builder.build(self, self.sim.character, self.sim.variant, self.sim.muted)
        menu.exec(global_pos)
        menu.deleteLater()

    def _copy_last_reply(self) -> None:
        """把上一句回答的全文复制进剪贴板。气泡只显示前三行，长回答从这里拿全文。"""
        if self._last_reply:
            QApplication.clipboard().setText(self._last_reply)

    def _show_last_reply(self) -> None:
        """弹个小窗读上一句回答的全文。非模态：开着也不挡着跟桌宠互动。"""
        if not self._last_reply:
            return
        dialog, old = QDialog(None), self._reply_dialog
        if old is not None:
            old.close()
        dialog.setWindowTitle(i18n.tr("reply_window_title"))
        dialog.setFont(ui_font(13))
        dialog.resize(420, 320)
        text = QTextEdit()
        text.setReadOnly(True)
        text.setFrameShape(QTextEdit.Shape.NoFrame)
        text.setPlainText(self._last_reply)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.addWidget(text)
        self._reply_dialog = dialog  # 持住引用，不然窗口一闪就被回收
        dialog.show()

    # ------------------------------------------------------------ 鼠标
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.RightButton:
            self._open_menu(e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        self._pressed = True
        self._press_pos = e.globalPosition().toPoint()
        g = self.geometry()
        self._grab_dx = self._press_pos.x() - g.x()
        self._grab_dy = self._press_pos.y() - g.y()

    def mouseMoveEvent(self, e) -> None:
        if not self._pressed:
            return
        gp = e.globalPosition().toPoint()
        if not self._dragging and (gp - self._press_pos).manhattanLength() > self.DRAG_THRESHOLD:
            self._dragging = True
            self.sim.pick_up()  # 被拎起: 抗议地叫一声
        if self._dragging:
            self.move(gp.x() - self._grab_dx, gp.y() - self._grab_dy)
            g = self.geometry()
            self.sim.drag_to(g.x() + PAD + SW // 2, g.y() + FEET_IN_WINDOW + FEET_LIFT)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        was_drag = self._dragging
        self._pressed = False
        self._dragging = False
        if was_drag:
            self.sim.drop()  # 松手: 自由落体
        else:
            local = e.position().toPoint()
            self.sim.pat(local.x(), local.y())

    def mouseDoubleClickEvent(self, e) -> None:
        local = e.position().toPoint()
        self.sim.pet(local.x(), local.y())

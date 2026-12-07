"""桌宠窗口：把 PetSim 画到桌面上，把鼠标输入翻译给 sim。

窗口只管「怎么画、怎么收输入」，不管行为规则。想加一种互动：在 sim 里加
方法，然后在这里（或 menu.py）接一个入口。

这个窗口认识好几块屏幕：桌宠在哪块屏幕上，活动的范围就是那块的可用区域；
被拖到另一块上、拔掉了显示器、换了分辨率，它都不会丢。
"""

import functools
import logging
import time
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QDialog, QTextEdit, QVBoxLayout, QWidget

from deskling import platform
from deskling.ai.chat import Conversation
from deskling.audio.player import SoundPlayer
from deskling.behavior.idle_actions import IdleActionScheduler
from deskling.behavior.sim import Bounds, PetSim, clamp_to_bounds, pick_screen_rect
from deskling.core import i18n
from deskling.layout import (
    BUBBLE_AREA,
    FEET_IN_WINDOW,
    FEET_LIFT,
    PAD,
    PIVOT_Y,
    SW,
    WINDOW_H,
)
from deskling.render.accessories import butterfly_pos, draw_butterfly, draw_snow
from deskling.render.gaze import eye_gaze_offset, gaze_vector, quantize_gaze
from deskling.render.motion import (
    bubble_transform,
    combine_scale,
    jump_crouch,
    land_squash,
    settle_pop,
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

# 造型坐标里的脚底 (62, GROUND) 对应到窗口里的这一点：身体缩放（落地压扁、起跳下蹲）以它为轴
BODY_PIVOT = (PAD + SW // 2, FEET_IN_WINDOW - FEET_LIFT)
# 眼睛的大致位置（窗口坐标），算「眼珠朝哪边看」用
EYE_SPOT = (PAD + SW // 2 + 8, FEET_IN_WINDOW - 46)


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


def _scale_about(p: QPainter, pivot: Tuple[int, int], scale: Tuple[float, float]) -> None:
    """让画笔以 pivot 为轴缩放。scale 是 (1.0, 1.0) 时什么都不做——画出来的和
    没有动画时一模一样。"""
    if scale == (1.0, 1.0):
        return
    px, py = pivot
    p.translate(px, py)
    p.scale(scale[0], scale[1])
    p.translate(-px, -py)


class PetWindow(QWidget):
    DRAG_THRESHOLD = 6  # 鼠标移动超过这么多像素才算拖拽，否则算点击
    PURR_HOLD_MS = 400  # 左键按住超过 0.4 秒：进入「被摸着打呼噜」
    FESTIVAL_POLL_SEC = 30.0  # 今天过什么节（帽子、飘雪）：半分钟查一次日期就够了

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
        idle_actions: Optional[IdleActionScheduler] = None,
        accessory_for: Optional[Callable[[], Optional[str]]] = None,
        effect_for: Optional[Callable[[], Optional[str]]] = None,
        show_companion_card: Optional[Callable[[], None]] = None,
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
        self._bubble_since = 0.0  # 这句话是什么时候开始说的：气泡从这里「长」出来
        # 只记 AI 的回答：自言自语、系统提示不算，「上一句回答」永远指它。
        # 气泡只显示前三行，全文从这里复制、查看。
        self._last_reply = ""
        self._reply_dialog: Optional[QDialog] = None
        self._chat_hint_shown = False  # 第一次打开聊天框时教一句指令，只教一次
        self._pressed = False
        self._dragging = False
        self._purring = False
        self._hold_ended = False  # 按住摸到一半鼠标移出去了：松手时不算点了一下
        self._press_pos = QPoint()
        self._press_local = QPoint()
        self._grab_dx = 0
        self._grab_dy = 0
        self._purr_timer = QTimer(self, singleShot=True, interval=self.PURR_HOLD_MS)
        self._purr_timer.timeout.connect(self._begin_purr)

        # 画面上的几样「只看不说」的东西：发呆时的小动作、眼神、节日装扮
        self._idle_actions = idle_actions
        self._idle_action: Optional[str] = None
        self._gaze = (0, 0)
        self._accessory_for = accessory_for
        self._effect_for = effect_for
        self._accessory: Optional[str] = None
        self._effect: Optional[str] = None
        self._festival_checked = float("-inf")
        self._reduced_motion = platform.reduce_motion_enabled()

        self.show_companion_card = show_companion_card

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
        if self._purring:
            self._purring = False
            self.sim.stop_purr()
        self.player.purr(0.0)  # 藏起来的时候不能还在打呼噜

    def set_hidden(self, hidden: bool) -> None:
        """藏起来：不画也不走，但托盘里还在。再显示时从停下的地方接着来。"""
        if hidden:
            self.stop()
            self.hide()
        else:
            self.start()

    def refresh_motion_pref(self) -> None:
        """系统「减弱动态效果」的开关可能被改过：重新问一次。"""
        self._reduced_motion = platform.reduce_motion_enabled()
        self.sim.set_reduced_motion(self._reduced_motion)

    # ------------------------------------------------------------ 屏幕
    def screen_rect(self) -> QRect:
        """桌宠活动的屏幕范围：它脚下那一块的可用区域（多显示器时跟着它走）。"""
        rects = [screen.availableGeometry() for screen in QApplication.screens()]
        hit = pick_screen_rect(rects, self.sim.x, self.sim.y - 1)
        if hit is not None:
            return hit
        screen = QApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else QRect(0, 0, 800, 600)

    def _keep_on_screen(self, bounds: Bounds) -> None:
        """换了分辨率、拔掉了显示器之后，它可能站在所有屏幕之外：把它挪回最近的屏幕里。
        正在走进来 / 走出去、或者被主人拖着的时候不管。"""
        sim = self.sim
        if sim.is_entering or sim.is_exiting or self._dragging:
            return
        if bounds.left <= sim.x <= bounds.right and sim.y <= bounds.bottom + 1:
            return
        cx, cy = clamp_to_bounds(sim.x, sim.y, bounds)
        sim.place_at(cx, cy)
        log.info("屏幕范围变了，桌宠被挪回屏幕内: (%s, %s)", cx, cy)

    def come_to_cursor_screen(self) -> None:
        """右键菜单「到这块屏幕来」：直接挪到鼠标所在那块屏幕的右下角。"""
        pos = QCursor.pos()
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        rect = screen.availableGeometry() if screen is not None else QRect(0, 0, 800, 600)
        sim = self.sim
        sim.interrupt()
        x = min(max(rect.left() + 40, pos.x()), rect.right() - 40)
        sim.place_at(x, rect.bottom() + 1)
        if sim.state in ("fall", "held"):
            sim.set_state("idle")
        self.move(*self._window_pos_for_feet(sim.x, sim.y))
        self.update()

    # ------------------------------------------------------------ PetSink
    def say(self, text: str) -> None:
        now = self._clock()
        if text != self.bubble or now >= self.bubble_until:
            self._bubble_since = now  # 新的一句话：气泡从头长出来
        self.bubble = text
        self.bubble_until = now + max(1.6, 0.16 * len(text) + 1.2)
        self.update()

    def call(self) -> None:
        self.player.play(self.sim.character_id)

    def purr(self, level: float) -> None:
        """呼噜声：level 0 ~ 1 是享受程度（越高越响），0 是停。"""
        self.player.purr(level)

    def bubble_showing(self) -> bool:
        return bool(self.bubble) and self._clock() < self.bubble_until

    # ------------------------------------------------------------ 坐标
    @staticmethod
    def _window_pos_for_feet(x: int, y: int):
        return x - PAD - SW // 2, y - FEET_IN_WINDOW - FEET_LIFT

    # ------------------------------------------------------------ 主循环
    @_guarded()
    def tick(self) -> None:
        now = self._clock()
        bounds = Bounds.from_rect(self.screen_rect())
        self.sim.step(now, bounds, self._idle_fn)
        self._keep_on_screen(bounds)
        if self.anim_timer.interval() != self.sim.anim_ms:
            self.anim_timer.setInterval(self.sim.anim_ms)
        if self.upkeep is not None:
            self.upkeep.tick(now)
        self._update_look(now)
        self.move(*self._window_pos_for_feet(self.sim.x, self.sim.y))
        self._place_chat()
        self.update()

    def _update_look(self, now: float) -> None:
        """每一拍算一次「画面上该有什么」：小动作、眼神、节日装扮。
        决策放在这里而不是 paintEvent 里——重画可能一拍好几次，不能拿它当节拍。"""
        sim = self.sim
        self._idle_action = None
        if self._idle_actions is not None:
            _visual, started = self._idle_actions.tick(sim.state, now)
            self._idle_action = self._idle_actions.current
            if started is not None:
                sim.on_idle_action(started, now)

        self._gaze = (0, 0)
        if sim.state == "idle" and self._idle_action is None:
            local = self.mapFromGlobal(QCursor.pos())
            dx, dy = eye_gaze_offset(EYE_SPOT[0], EYE_SPOT[1], local.x(), local.y())
            self._gaze = quantize_gaze(dx, dy)

        if now - self._festival_checked >= self.FESTIVAL_POLL_SEC:
            self._festival_checked = now
            self._accessory = self._accessory_for() if self._accessory_for is not None else None
            self._effect = self._effect_for() if self._effect_for is not None else None

    def _visual_state(self, now: float) -> str:
        """这一帧按哪个状态画。平时就是 sim 的状态；发呆时换成小动作，眨眼时换成眨眼。"""
        state = self.sim.state
        if state in BLINK_STATES and now < self.sim.blink_until:
            return "blink"
        if state == "idle" and self._idle_action is not None:
            return self._idle_action
        return state

    def _body_scale(self, now: float) -> Tuple[float, float]:
        """身体的缩放：落地的挤压回弹、起跳前的下蹲、趴下 / 站起来的缓冲。
        系统开了「减弱动态效果」就全都没有。静止时精确是 (1.0, 1.0)。"""
        if self._reduced_motion:
            return (1.0, 1.0)
        sim = self.sim
        scale = land_squash(now - sim.last_landed_at)
        if sim.jump_pending:
            scale = combine_scale(scale, jump_crouch(now - sim.crouch_at))
        if sim.state == "sleep" or sim.state_changed_from == "sleep":
            scale = combine_scale(scale, settle_pop(now - sim.state_changed_at))
        return scale

    # ------------------------------------------------------------ 画面
    @_guarded()
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        now = self._clock()
        sim = self.sim
        flipped = sim.flip

        visual_state = self._visual_state(now)
        dpr = max(1.0, float(self.devicePixelRatioF()))  # Windows 125% / 150% 缩放下也清楚
        bank = sprites(dpr)
        pool = bank.frames(
            sim.character_id, sim.variant, visual_state, flipped, accessory=self._accessory
        )
        frame = None
        if pool:
            index = sim.frame_i % len(pool)
            frame = pool[index]
            if visual_state == "idle" and self._gaze != (0, 0):
                # 发呆时眼珠朝鼠标的方向偏一点。朝左的帧是镜像出来的，所以横向要反过来
                gazed = bank.gaze_frame(
                    sim.character_id,
                    sim.variant,
                    "idle",
                    index,
                    flipped,
                    gaze_vector(self._gaze, flipped=flipped),
                )
                if gazed is not None:
                    frame = gazed

        # 桌宠：画布顶画在 FEET_IN_WINDOW - PIVOT_Y——脚底正好落在窗口内 FEET_IN_WINDOW 处
        if frame is not None:
            p.save()
            _scale_about(p, BODY_PIVOT, self._body_scale(now))
            p.drawPixmap(PAD, FEET_IN_WINDOW - PIVOT_Y, frame)
            p.restore()

        if self._idle_action == "chase":
            # 追蝴蝶：蝴蝶在它脸前面飞。它朝右画时蝴蝶在右边，朝左时在左边
            facing = -1.0 if flipped else 1.0
            bx, by = butterfly_pos(BODY_PIVOT[0] + facing * 52.0, BODY_PIVOT[1] - 6.0, now % 3600.0)
            draw_butterfly(p, bx, by, now)

        # 睡觉 Zzz / 跳舞音符
        glyph, color = float_color(sim.state)
        if glyph:
            draw_floats(p, glyph, color, now, self._float_font)

        # 节日的飘雪（在气泡下面）
        if self._effect == "snow":
            draw_snow(p, 0.0, 0.0, float(self.width()), 96.0, now)

        # 气泡：长出来、收回去，不是闪现
        if self.bubble and now < self.bubble_until:
            opacity, scale, rise = bubble_transform(
                now - self._bubble_since,
                self.bubble_until - now,
                reduced_motion=self._reduced_motion,
            )
            p.save()
            p.setOpacity(opacity)
            _scale_about(p, (PAD + SW // 2, BUBBLE_AREA), (scale, scale))
            if rise:
                p.translate(0.0, rise)
            draw_bubble(p, self.bubble, PAD + SW // 2, self.width(), self._bubble_font)
            p.restore()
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
        self.sim.interrupt()  # 你来跟它说话了：正在放的剧情就此打住
        self.say(i18n.tr("chat_thinking"))
        self.chat.begin_send()

    def _on_reply(self, say: str, action: str) -> None:
        self.chat.end_send()
        self.chat.clear()
        self._last_reply = say  # 只有 AI 真正答话才更新；中间的自言自语不碰它
        self.say(say)
        self.sim.note_chat()  # 聊完一轮：羁绊和陪伴统计各记一笔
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

    def bond_label(self) -> str:
        """右键菜单顶上那行小字：现在到了哪个阶段。"""
        lang = i18n.language()
        return i18n.tr("bond_stage", name=self.sim.bond.level.display_name(lang))

    def story_menu(self) -> List[Tuple[str, str]]:
        story = self.sim.story
        if story is None:
            return []
        return [(beat.id, beat.title) for beat in story.replayable()]

    def _open_menu(self, global_pos: QPoint) -> None:
        self.sim.interrupt()  # 点开菜单就是来找它了：正在放的剧情不用接着放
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
            quit_app=self.request_quit,
            open_settings=self.open_settings,
            bond_label=self.bond_label(),
            come_here=self.come_to_cursor_screen,
            replay_story=self.sim.replay_story,
            story_beats=self.story_menu(),
            show_companion_card=self.show_companion_card,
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

    def request_quit(self) -> None:
        """点了退出：先让它走回屏幕边道个别（谢幕）；谢幕途中再点一次立刻退出。
        它本来就藏着的时候（「先藏一会儿」）直接退出，没有什么好谢幕的。"""
        app = QApplication.instance()
        quit_fn = app.quit if app is not None else (lambda: None)
        if not self.isVisible():
            quit_fn()
            return
        self._purr_timer.stop()
        self._pressed = False
        self._purring = False
        # 已经在谢幕中的话，这一句会让它立刻结束（见 PetSim.begin_exit）
        self.sim.begin_exit(Bounds.from_rect(self.screen_rect()), on_done=quit_fn)

    # ------------------------------------------------------------ 鼠标
    def _begin_purr(self) -> None:
        """左键按住够了 PURR_HOLD_MS：进入「被摸着打呼噜」。"""
        if not self._pressed or self._dragging:
            return
        self._purring = bool(self.sim.start_purr(self._press_local.x(), self._press_local.y()))

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.RightButton:
            self._open_menu(e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        self._pressed = True
        self._purring = False
        self._hold_ended = False
        self._press_pos = e.globalPosition().toPoint()
        self._press_local = e.position().toPoint()
        g = self.geometry()
        self._grab_dx = self._press_pos.x() - g.x()
        self._grab_dy = self._press_pos.y() - g.y()
        self._purr_timer.start()

    def mouseMoveEvent(self, e) -> None:
        if not self._pressed:
            return
        gp = e.globalPosition().toPoint()
        if not self._dragging and (gp - self._press_pos).manhattanLength() > self.DRAG_THRESHOLD:
            self._purr_timer.stop()
            if self._purring:  # 摸到一半把它拎起来了：呼噜声停
                self._purring = False
                self.sim.stop_purr()
            self._dragging = True
            self.sim.pick_up()  # 被拎起: 抗议地叫一声
        if self._dragging:
            self.move(gp.x() - self._grab_dx, gp.y() - self._grab_dy)
            g = self.geometry()
            self.sim.drag_to(g.x() + PAD + SW // 2, g.y() + FEET_IN_WINDOW + FEET_LIFT)
        elif self._purring:
            local = e.position().toPoint()
            self.sim.move_purr(local.x(), local.y())

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        self._purr_timer.stop()
        was_drag = self._dragging
        was_purr = self._purring
        ended = self._hold_ended
        self._pressed = False
        self._dragging = False
        self._purring = False
        self._hold_ended = False
        if was_drag:
            self.sim.drop()  # 松手: 自由落体
        elif was_purr:
            self.sim.stop_purr()  # 摸够了: 呼噜声慢慢停下
        elif ended:
            pass  # 摸到一半移出去了，呼噜声已经停过
        else:
            local = e.position().toPoint()
            self.sim.pat(local.x(), local.y())

    def leaveEvent(self, _e) -> None:
        """按住摸到一半鼠标移出了它身上：算松手，呼噜声慢慢停下。"""
        if self._purring and not self._dragging:
            self._purr_timer.stop()
            self._purring = False
            self._pressed = False
            self._hold_ended = True
            self.sim.stop_purr()

    def mouseDoubleClickEvent(self, e) -> None:
        local = e.position().toPoint()
        self.sim.pet(local.x(), local.y())

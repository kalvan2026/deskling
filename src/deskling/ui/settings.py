"""设置窗口：像 macOS 系统设置那样组织——左边分类导航（常规 / 作息 / 陪伴 / 记忆 /
AI 对话 / 资源包），右边一行一行「左标签、右控件」。没有保存按钮：任何一项改动
立刻写进 config.json 并应用（文本框在回车或失焦时落盘，数字框的连续点按会在
半秒内聚成一次写）。保存的反馈放在窗口底部的状态条里，出错也在那里说清楚。

观感是设计提案里的 B 方向（build/ui-proposals.html）：暖白侧栏、白内容区、
细分隔的行、暖橘做唯一的动作色。开关和侧栏导航是自绘的（三个平台长得
一致），数字框、下拉、按钮这些仍交给系统形态。

按「Configure 面」的规矩做：低装饰、信息摆整齐、保存状态清楚。状态切换有
连续过渡（docs/design/PRINCIPLES.md）：开关的圆点滑动 160 毫秒，随时可打断。

保存时以打开窗口那一刻的配置为底（``settings_values``），只拿界面上的值去盖
对应的键：以后配置里多了一项、界面还没跟上，它也不会被默认值悄悄冲掉。
"""

from __future__ import annotations

import copy
import logging
import math
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QThread,
    QTime,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QAction, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTimeEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from deskling import APP_NAME, VERSION, platform
from deskling.ai.client import AIError, chat_completion
from deskling.core import i18n, paths
from deskling.core.config import (
    AppConfig,
    config_from_dict,
    load_config,
    settings_values,
    write_config,
)
from deskling.ui import icons
from deskling.ui.fonts import ui_font
from deskling.ui.update import UpdateWorker

log = logging.getLogger(__name__)

# (新配置, 是否静音)。任何一项改动落盘之后调用，让正在运行的桌宠立刻按新设置来。
OnSave = Callable[[AppConfig, bool], None]
# 记忆页的三个回调：(id, 类型, 内容) 的列表、忘掉一条、全部忘掉。记忆不在配置里，
# 由调用方给它：窗口只管显示和转达，不知道存在哪。
MemoryList = Callable[[], Sequence[Tuple[str, str, str]]]
MemoryForget = Callable[[str], None]
MemoryClear = Callable[[], None]

PAGE_WIDTH = 640
SIDEBAR_WIDTH = 184
# 侧栏自己的内容（小像 + 六个分类）需要的最小高度
SIDEBAR_MIN = 350
# 窗口高度跟当前页走，再矮也不低于这个值，免得换页时跳得太狠
MIN_WINDOW_HEIGHT = 420

# 侧栏的分类，从上到下。页面的顺序必须和它一致（内容区用同一个下标取页）。
NAV_ITEMS = (
    ("tab_general", "⚙️"),
    ("tab_rhythm", "⏱️"),
    ("tab_company", "🍵"),
    ("tab_memory", "🧠"),
    ("tab_ai", "💬"),
    ("tab_packs", "🧩"),
)

# 免打扰时段刚打开、又还没存过时间时给的建议值；就寝时间在读不出存好的值时兜底
QUIET_DEFAULT = ("22:00", "08:00")
BEDTIME_FALLBACK = ("23:30", "00:30")
FIELD_WIDTH = 84  # 数字框、时间框的统一宽度，右缘才对得齐
SLIDER_WIDTH = 132  # 音量滑块的长度
MEMORY_LIST_MAX = 264  # 记忆列表最高这么高，再多的在列表里滚
# 记忆的类型 -> 行首那枚类型小牌的词条
MEMORY_KIND_KEYS = {
    "name": "memory_kind_name",
    "todo": "memory_kind_todo",
    "preference": "memory_kind_preference",
    "fact": "memory_kind_fact",
}

# 配色与 DESIGN.md 对齐：暖白纸面 + 白内容区 + 橘色做唯一的动作色
SURFACE = "#fbf6f0"  # 窗口/侧栏底色（colors.surface）
SIDE_EDGE = "#efe6da"  # 侧栏右缘的细分隔
CONTENT = "#ffffff"  # 内容区白底
ROW_EDGE = "#f1ebe2"  # 行与行之间的细分隔
FIELD_EDGE = "#e9d8c3"  # 输入框描边
ACCENT = "#f5a35c"  # 橘色：开关、输入框聚焦、动作
ACCENT_DEEP = "#e88a3c"  # 橘色的按下/描边，深一号
INK = "#463a34"  # 正文文字（colors.secondary）
HINT = "#9a9188"  # 说明文字的暖灰
SECT = "#96897c"  # 小节标题的暖灰
ERROR = "#b4433a"
SWITCH_OFF = "#d8cfc4"  # 开关没开时的胶囊

# 动效时长（毫秒）。PRINCIPLES.md：过渡在 120～240 毫秒之间。
# 系统开「减弱动态效果」时，位移类动画取消，只保留 150ms 的淡入淡出。
PAGE_FADE_MS = 150
NAV_PILL_MS = 240
PAGE_SLIDE_PX = 14  # 换页内容从侧栏同侧进入的位移
OPEN_MS = 170
SWITCH_MS = 160
# 数字框连续点按的落盘防抖：停手半秒后才写，避免一口气写十次盘
SAVE_DEBOUNCE_MS = 500
# 「已保存」在状态条上停留多久，然后回到「改动即时生效」
SAVED_FLASH_MS = 2500

STYLE = f"""
QDialog {{ background-color: {SURFACE}; }}
QFrame#side {{
    background-color: {SURFACE};
    border-right: 1px solid {SIDE_EDGE};
}}
QFrame#statusbar {{
    background-color: {SURFACE};
    border-top: 1px solid {SIDE_EDGE};
}}
QStackedWidget {{ background-color: {CONTENT}; }}
QLabel {{ color: {INK}; background: transparent; font-size: 13px; }}
QLabel#hint {{ color: {HINT}; font-size: 12px; }}
QLabel#sect {{
    color: {SECT};
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.3px;
}}
QLineEdit, QSpinBox, QTimeEdit, QComboBox {{
    font-size: 13px;
    background-color: #ffffff;
    color: {INK};
    border: 1px solid {FIELD_EDGE};
    border-radius: 8px;
    padding: 4px 8px;
    min-height: 22px;
    selection-background-color: #ffd9b0;
}}
QLineEdit:hover, QSpinBox:hover, QTimeEdit:hover, QComboBox:hover {{ border-color: #e8c79a; }}
QLineEdit:focus, QSpinBox:focus, QTimeEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
/* 置灰：总开关关掉时，它底下那几行连同标签一起淡下去 */
QLineEdit:disabled, QSpinBox:disabled, QTimeEdit:disabled, QComboBox:disabled {{
    color: {HINT};
    background-color: #fbf8f4;
    border-color: #f0e8dd;
}}
QLabel:disabled {{ color: {HINT}; }}
QPushButton:disabled {{ color: {HINT}; background-color: #fbf8f4; border-color: #f0e8dd; }}
/* 记忆的类型标签：一枚奶油色的小圆牌，只有这一处用它 */
QLabel#tag {{
    background-color: #fff0de;
    color: #8a6446;
    border: 1px solid #f5dcc2;
    border-radius: 9px;
    padding: 0 7px;
    font-size: 11px;
}}
QLabel#tag:disabled {{ background-color: #f6f1ea; color: {HINT}; border-color: #ece4d8; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background-color: #ffffff;
    color: {INK};
    border: 1px solid {FIELD_EDGE};
    border-radius: 8px;
    selection-background-color: #ffe8cb;
    selection-color: {INK};
    padding: 4px;
}}
QCheckBox {{ color: {INK}; background: transparent; spacing: 7px; }}
QPushButton {{
    font-size: 13px;
    background-color: #ffffff;
    color: {INK};
    border: 1px solid {FIELD_EDGE};
    border-radius: 8px;
    padding: 5px 14px;
    min-height: 20px;
}}
QPushButton:hover {{ background-color: #fff3e2; border-color: {ACCENT}; }}
QPushButton:pressed {{ background-color: #ffe8cb; }}
QPushButton:checked {{ background-color: #ffe8cb; border-color: {ACCENT}; }}
/* 音量滑块的轨道和把手按主题配色画。系统的滑块在深色外观下轨道是半透明的浅色，
   落在这块白底上就看不见了（只剩一枚悬空的圆把手）；这样画三个平台、深浅外观都看得见 */
QSlider::groove:horizontal {{
    height: 4px;
    background: {SWITCH_OFF};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 8px;
    background: #ffffff;
    border: 1px solid {SWITCH_OFF};
}}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus {{ border-color: {ACCENT}; }}
QToolButton#nav {{
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 7px 10px;
    text-align: left;
    color: {INK};
    font-size: 13px;
}}
QToolButton#nav:checked {{ font-weight: 600; }}
QFrame#pill {{ background: #f0e4d2; border-radius: 8px; }}
QFrame#row {{ border-bottom: 1px solid {ROW_EDGE}; }}
QFrame#row:hover {{ background: #fbf7f1; }}
"""


class _Switch(QAbstractButton):
    """自绘开关：40×24 的胶囊 + 会滑动的圆点，三个平台长得一样。

    键盘可达：空格切换（QAbstractButton 自带），用键盘 Tab 到它时画一圈橘色焦点线。
    圆点滑动 160 毫秒（OutCubic），随时可打断——动画只管好看，状态以 isChecked 为准。
    """

    KNOB = 20  # 圆点直径
    W, H = 40, 24
    PAD = 2  # 圆点离胶囊边缘的距离

    def __init__(self, checked: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.resize(self.W, self.H)
        self._pos = 1.0 if checked else 0.0  # 圆点位置 0..1，动画只推这个数
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(SWITCH_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_step)
        self.toggled.connect(self._slide)

    def sizeHint(self) -> QSize:
        return QSize(self.W, self.H)

    def _slide(self, on: bool) -> None:
        if platform.reduce_motion_enabled():  # 减弱动态：不位移，直接到位
            self._on_step(1.0 if on else 0.0)
            return
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _on_step(self, value) -> None:
        self._pos = float(value)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        track = QRectF(0.5, 0.5, self.W - 1, self.H - 1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT if self.isChecked() else SWITCH_OFF))
        p.drawRoundedRect(track, self.H / 2 - 0.5, self.H / 2 - 0.5)
        x = self.PAD + self._pos * (self.W - self.KNOB - self.PAD * 2)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, self.PAD, self.KNOB, self.KNOB))
        if self.hasFocus() and self.focusProxy() is None:
            # 键盘焦点的橘色细圈；鼠标党看不到它
            p.setPen(QPen(QColor(ACCENT), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(track.adjusted(-1, -1, 1, 1), self.H / 2, self.H / 2)
        p.end()


def _page_of(tab_key: str) -> int:
    """某个分类在内容区的下标（和侧栏用的是同一份顺序）。"""
    return next(i for i, (key, _emoji) in enumerate(NAV_ITEMS) if key == tab_key)


def _parse_hhmm(text: str) -> Optional[QTime]:
    """把 "23:30" / "9:05" 读成时刻；读不了返回 None。"""
    for fmt in ("HH:mm", "H:mm"):
        moment = QTime.fromString(str(text or "").strip(), fmt)
        if moment.isValid():
            return moment
    return None


class _TimeEdit(QTimeEdit):
    """24 小时制的时间框（HH:mm）：没有上下小箭头，直接键入、滚轮、方向键。

    分钟一档一刻钟——就寝时间、免打扰时段用不着精确到一分。小时到 23 再往上
    回到 0：它填的是一天里的时刻，不是一段时长。
    """

    STEP = 15

    def __init__(self, moment: QTime, parent=None) -> None:
        super().__init__(moment, parent)
        self.setDisplayFormat("HH:mm")
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setWrapping(True)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setFixedWidth(FIELD_WIDTH)

    def hhmm(self) -> str:
        """配置里存的样子："HH:mm"。"""
        return self.time().toString("HH:mm")

    def stepBy(self, steps: int) -> None:
        section = QTimeEdit.Section.MinuteSection
        if self.currentSection() != section:
            super().stepBy(steps)
            return
        total = self.time().hour() * 60 + self.time().minute()
        if steps > 0:
            total = (total // self.STEP + steps) * self.STEP
        else:
            total = -((-total // self.STEP - steps) * self.STEP)  # 向下落到上一档
        total %= 24 * 60
        self.setTime(QTime(total // 60, total % 60))
        self.setCurrentSection(section)


class _MemoryList(QScrollArea):
    """记忆列表的滚动框：高度跟着内容走，最多 ``MAX``，再多的在框里滚，
    免得记的东西一多，设置窗口被撑到比屏幕还高。"""

    MAX = MEMORY_LIST_MAX

    def __init__(self, on_resized: Callable[[], None], parent=None) -> None:
        super().__init__(parent)
        self._on_resized = on_resized
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.box = QVBoxLayout()
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(0)
        holder = QWidget()
        holder.setLayout(self.box)
        self.setWidget(holder)

    def fit_height(self) -> None:
        """按现在的宽度和内容定高度。内容换了、视口变了宽之后都要叫一次。"""
        body = self.widget()
        if body is None:
            return
        self.box.activate()
        if body.hasHeightForWidth():
            height = body.heightForWidth(self.viewport().width())
        else:
            height = body.sizeHint().height()
        self.setFixedHeight(min(height, self.MAX))
        self._on_resized()

    def viewportEvent(self, event) -> bool:
        handled = super().viewportEvent(event)
        if event.type() == QEvent.Type.Resize:
            self.fit_height()  # 变宽了，换行的地方会变，高度得重算
        return handled


def _confirm(parent: QWidget, title_key: str, text_key: str, confirm_key: str) -> bool:
    """两颗按钮的确认框：一颗「取消」，一颗是那件要确认的事。回车和 Esc 都算取消。

    按钮的文字走 i18n 而不用 Qt 自带的 Yes/No：那两颗不会跟着界面语言换。
    """
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(i18n.tr(title_key))
    box.setText(i18n.tr(text_key))
    cancel = box.addButton(i18n.tr("cancel"), QMessageBox.ButtonRole.RejectRole)
    confirm = box.addButton(i18n.tr(confirm_key), QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is confirm


class PingWorker(QThread):
    """「测试连接」：真的向模型发一句很短的话，只报通不通，不展示回复内容。"""

    done = Signal(str, bool)  # 一句结果, 是否成功

    def __init__(self, ai, parent=None) -> None:
        super().__init__(parent)
        self.ai = ai

    def run(self) -> None:
        try:
            # 只验证链路：一点点额度就够；回复内容是什么不影响结论
            chat_completion(self.ai, [{"role": "user", "content": "你好"}], max_tokens=32)
            self.done.emit(i18n.tr("ping_ok"), True)
        except AIError as e:
            # 服务器应答了、只是内容读不出来（空回复/结构不认识）：链路本身是通的
            if e.kind in ("empty", "protocol"):
                self.done.emit(i18n.tr("ping_ok"), True)
            else:
                self.done.emit(e.message, False)
        except Exception as e:  # noqa: BLE001 - 任何失败都变成一句看得懂的提示
            self.done.emit(i18n.tr("ping_error", detail=str(e))[:60], False)


class SettingsDialog(QDialog):
    def __init__(
        self,
        config: AppConfig,
        *,
        home: Path,
        muted: bool,
        on_save: OnSave,
        diagnose: Optional[Callable[[], str]] = None,
        character: Optional[str] = None,
        variant: Optional[str] = None,
        companion: Optional[Callable[[], Optional[Tuple[str, int, float]]]] = None,
        show_card: Optional[Callable[[], None]] = None,
        memories: MemoryList = None,
        forget_memory: MemoryForget = None,
        clear_memories: MemoryClear = None,
        parent=None,
    ) -> None:
        """
        ``companion`` 返回此刻的相伴情况 (阶段名, 在一起几天, 陪着几小时)，用来在
        「常规」页显示一行；``show_card`` 打开陪伴卡。不传就不显示这一行。

        ``memories`` 返回它记住的事 [(id, 类型, 内容), ...]，类型是 name / todo /
        preference / fact；``forget_memory(id)`` 忘掉一条，``clear_memories()`` 全部忘掉。
        三个都不传，记忆页就只剩开关和说明，不出列表。
        """
        super().__init__(parent)
        self._home = Path(home)
        self._companion = companion
        self._show_card = show_card
        self._memories_fn = memories
        self._forget_memory = forget_memory
        self._clear_memories = clear_memories
        self._original = config
        self._on_save = on_save
        self._diagnose = diagnose
        self._character = character
        self._variant = variant
        self._key_edited = False
        self._ping: Optional[PingWorker] = None
        self._update_worker: Optional[UpdateWorker] = None
        self._first_show = True
        # 文案登记表：每项是 (设文字的回调, 词条 key, 占位符参数)。换语言时重放一遍。
        self._tr: List[Tuple[Callable[[str], None], str, dict]] = []
        self._saved_flash = QTimer(self)
        self._saved_flash.setSingleShot(True)
        self._saved_flash.timeout.connect(lambda: self._settle_status(fade=True))
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DEBOUNCE_MS)
        self._save_timer.timeout.connect(self._apply)

        self._put(self.setWindowTitle, "window_title", app=APP_NAME)
        self.setMinimumWidth(PAGE_WIDTH)
        self.setFont(ui_font(13))
        self.setStyleSheet(STYLE)

        # 页面顺序和侧栏的 NAV_ITEMS 一一对应：内容区和侧栏用同一个下标。
        # 内容区和状态条先建好：记忆列表一变高就会回来收窗口高度，那两样得已经在
        content = QStackedWidget()
        self._content = content
        self._statusbar = self._status_bar()
        content.addWidget(self._general_page(config, muted))
        content.addWidget(self._rhythm_page(config))
        content.addWidget(self._company_page(config))
        content.addWidget(self._memory_page(config))
        content.addWidget(self._ai_page(config))
        content.addWidget(self._packs_page(config))
        self._memory_page_index = _page_of("tab_memory")

        side, nav_group = self._sidebar(character, variant)
        nav_group.idClicked.connect(content.setCurrentIndex)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(side)
        body.addWidget(content, 1)
        root.addLayout(body, 1)
        root.addWidget(self._statusbar)
        self._content.currentChanged.connect(self._on_page_switched)

        self.setFixedWidth(PAGE_WIDTH)
        self._fit_height()

    # ------------------------------------------------------------ 窗口骨架
    def _sidebar(
        self, character: Optional[str], variant: Optional[str]
    ) -> Tuple[QWidget, QButtonGroup]:
        """左侧栏：桌宠的小像和名字，下面是几个分类。选中态是一颗会滑过去的胶囊。"""
        side = QFrame(objectName="side")
        side.setFixedWidth(SIDEBAR_WIDTH)
        box = QVBoxLayout(side)
        box.setContentsMargins(12, 14, 12, 12)
        box.setSpacing(4)

        me = QHBoxLayout()
        me.setContentsMargins(6, 0, 6, 12)
        me.setSpacing(10)
        avatar = self._avatar(self._character, self._variant)
        if avatar is not None:
            me.addWidget(avatar)
        who = QVBoxLayout()
        who.setSpacing(0)
        name = QLabel(self._pet_name())
        name.setObjectName("meName")
        name.setStyleSheet("font-size: 13px; font-weight: 600;")
        who.addWidget(name)
        sub = QLabel(APP_NAME)
        sub.setObjectName("meSub")
        sub.setStyleSheet(f"color: {SECT}; font-size: 11px;")
        who.addWidget(sub)
        me.addLayout(who)
        me.addStretch(1)
        self._pet_name_label = name
        box.addLayout(me)

        # 滑动的选中胶囊：和 PRINCIPLES 里「标签的选中胶囊在页签之间滑动」同一种过渡
        self._pill = QFrame(side, objectName="pill")
        self._pill.hide()
        self._nav_buttons: List[QToolButton] = []

        group = QButtonGroup(self)
        group.setExclusive(True)
        for i, (key, emoji) in enumerate(NAV_ITEMS):
            btn = QToolButton(objectName="nav")
            btn.setIcon(icons.emoji_icon(emoji))
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            group.addButton(btn, i)
            box.addWidget(btn)
            self._put(btn.setText, key)
            self._nav_buttons.append(btn)
        box.addStretch(1)
        group.idClicked.connect(lambda _id: self._slide_pill(animate=True))
        return side, group

    def _slide_pill(self, animate: bool = False) -> None:
        """把选中胶囊挪到当前分类的位置；布局还没排好就先不动。

        滑动走 motion-continuity 的 g 模式：前缘先走、后缘跟进（途中自然伸展）、
        最长处高度压缩约 15%、到点恢复落位。系统开着「减弱动态效果」就直接落位。
        动画永远从当前帧出发（中途再点一下是从现在的位置接管，不是从头重放）。
        """
        checked = next((b for b in self._nav_buttons if b.isChecked()), None)
        if checked is None:
            return
        g = checked.geometry()
        if g.width() <= 0:  # 布局没跑过（首次显示之前），量不出位置
            return
        target = QRect(g.x() - 4, g.y() - 2, g.width() + 8, g.height() + 4)
        self._pill.show()
        self._pill.lower()
        start = self._pill.geometry()
        movable = (
            animate
            and start != target
            and start.height() > 0
            and not platform.reduce_motion_enabled()
        )
        if not movable:
            self._pill.setGeometry(target)
            return

        def ease(t: float) -> float:  # OutCubic：快起慢收
            return 1 - (1 - t) ** 3

        going_right = target.x() >= start.x()

        def step(value) -> None:
            t = min(1.0, float(value))
            lead_t = min(1.0, t * 1.2)  # 前缘先走，后缘跟进
            if going_right:
                lead = start.right() + ease(lead_t) * (target.right() - start.right())
                trail = start.left() + ease(t) * (target.left() - start.left())
            else:
                lead = start.left() + ease(lead_t) * (target.left() - start.left())
                trail = start.right() + ease(t) * (target.right() - start.right())
            # 胶囊左缘就是后缘（trail），x 由它决定，不需要单独插值
            y = start.y() + ease(t) * (target.y() - start.y())
            h = start.height() * (1 - 0.15 * math.sin(math.pi * t))
            self._pill.setGeometry(QRect(int(trail), int(y), max(8, int(lead - trail)), int(h)))

        anim = QVariantAnimation(self._pill)
        anim.setDuration(NAV_PILL_MS)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.valueChanged.connect(step)
        anim.finished.connect(lambda: self._pill.setGeometry(target))  # 末帧钉回真实落位
        anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _status_bar(self) -> QFrame:
        """窗口底部一条细状态条：改动即时生效；出错了把原因放在这里。"""
        bar = QFrame(objectName="statusbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 6, 16, 6)
        self._status = QLabel("")
        self._status.setStyleSheet(f"color: {HINT}; font-size: 12px;")
        row.addWidget(self._status)
        row.addStretch(1)
        self._settle_status()
        self._statusbar = bar
        return bar

    def _settle_status(self, fade: bool = False) -> None:
        self._status.setText(i18n.tr("status_instant"))
        self._status.setStyleSheet(f"color: {HINT}; font-size: 12px;")
        if fade:  # 「已保存」闪完回到默认，也走一遍 150ms 淡入，不瞬跳
            self._fade_in_status()

    def _flash_saved(self, message: Optional[str] = None) -> None:
        """状态条上闪一下。默认是「已保存」；删记忆这类不落盘的事，换一句自己的话。"""
        self._status.setText(message or i18n.tr("status_saved"))
        self._status.setStyleSheet("color: #3e6b46; font-size: 12px;")
        self._fade_in_status()  # 快速淡入一下，让「已保存」被看见又不抢戏
        self._saved_flash.start(SAVED_FLASH_MS)

    def _fade_in_status(self) -> None:
        effect = QGraphicsOpacityEffect(self._status)
        effect.setOpacity(0.4)
        self._status.setGraphicsEffect(effect)
        anim = QVariantAnimation(self._status)
        anim.setDuration(PAGE_FADE_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(0.4)
        anim.setEndValue(1.0)
        anim.valueChanged.connect(effect.setOpacity)
        anim.finished.connect(lambda: self._status.setGraphicsEffect(None))
        anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _fail_status(self, message: str) -> None:
        self._status.setText(message)
        self._status.setStyleSheet(f"color: {ERROR}; font-size: 12px;")
        self._saved_flash.stop()

    # ------------------------------------------------------------ 页面骨架
    @staticmethod
    def _page() -> Tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(24, 16, 24, 16)
        box.setSpacing(0)
        return page, box

    def _sect(self, box: QVBoxLayout, key: str, *, first: bool = False) -> None:
        """小节标题：真正的分组语义，不是装饰。非第一个节头前面留出呼吸空间。"""
        if not first:
            box.addSpacing(14)
        label = QLabel()
        label.setObjectName("sect")
        box.addWidget(label)
        self._put(label.setText, key)
        box.addSpacing(4)

    def _rows(self, box: QVBoxLayout, *rows: QWidget) -> None:
        for row in rows:
            box.addWidget(row)

    @staticmethod
    def _bare_row() -> Tuple[QFrame, QHBoxLayout]:
        """一行的外壳：底下一道细分隔，上下各留 7px。"""
        frame = QFrame(objectName="row")
        row = QHBoxLayout(frame)
        row.setContentsMargins(0, 7, 0, 7)
        return frame, row

    def _row(self, label_key: str, ctl: QWidget, *, hint_key: Optional[str] = None) -> QFrame:
        """一行：左标签（可带说明小字），右控件。控件右缘对齐到同一条线。"""
        frame, row = self._bare_row()
        row.setSpacing(16)
        lab = QLabel()
        if hint_key:
            cell = QVBoxLayout()
            cell.setSpacing(1)
            cell.addWidget(lab)
            hint = self._note("")
            cell.addWidget(hint)
            row.addLayout(cell, 1)
            self._put(hint.setText, hint_key)
        else:
            row.addWidget(lab, 1)
        row.addWidget(ctl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._put(lab.setText, label_key)
        return frame

    def _row_block(self, label_key: str, ctl: QWidget, hint_key: str) -> QWidget:
        """一行 + 行下方全宽的说明小字。说明长的时候用这种，不跟控件列抢宽度。"""
        cell = QWidget()
        box = QVBoxLayout(cell)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        box.addWidget(self._row(label_key, ctl))
        hint = self._note("")
        box.addWidget(hint)
        self._put(hint.setText, hint_key)
        return cell

    def _set_rows_enabled(self, rows: Sequence[QWidget], on: bool) -> None:
        """总开关管着的那几行：关了就整行淡下去（标签一起），开了恢复。"""
        for row in rows:
            row.setEnabled(on)

    def _note(self, text: str) -> QLabel:
        """一句说明小字：暖灰、12px、会自动换行。"""
        label = QLabel(text)
        label.setObjectName("hint")
        label.setWordWrap(True)
        return label

    def _put(self, setter: Callable[[str], None], key: str, **kw) -> None:
        """登记一句会随界面语言变化的文案，现在就设上。"""
        setter(i18n.tr(key, **kw))
        self._tr.append((setter, key, kw))

    def _retranslate(self) -> None:
        """界面语言变了：把登记过的文案全部重放一遍。"""
        for setter, key, kw in self._tr:
            setter(i18n.tr(key, **kw))
        self._pet_name_label.setText(self._pet_name())
        self._refresh_companion()
        self._sync_memory_state()
        self._render_memories()  # 列表里的标签是建行时才取的词，重画一遍就换过来了
        self._settle_status()

    def _pet_name(self) -> str:
        from deskling.characters import get

        return get(self._character).display_name(i18n.language())

    def _fade_page_in(self, index: int) -> None:
        """换页：新页从侧栏同侧（左侧）平移 14px 进入，同时淡入（150 毫秒）。

        从 0.35 起淡、末帧钉回真实位置：动画万一卡住，页面也还是看得见、摆得正的。
        系统开着「减弱动态效果」时只淡入，不位移。
        """
        page = self._content.widget(index)
        if page is None:
            return
        effect = QGraphicsOpacityEffect(page)
        effect.setOpacity(0.35)
        page.setGraphicsEffect(effect)
        anim = QVariantAnimation(page)
        anim.setDuration(PAGE_FADE_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(0.35)
        anim.setEndValue(1.0)
        anim.valueChanged.connect(effect.setOpacity)
        anim.finished.connect(lambda: page.setGraphicsEffect(None))
        anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        if not platform.reduce_motion_enabled():
            final = page.pos()
            start = final - QPoint(PAGE_SLIDE_PX, 0)  # 从左侧进入，向右落位
            page.move(start)
            slide = QPropertyAnimation(page, b"pos", page)
            slide.setDuration(PAGE_FADE_MS)
            slide.setEasingCurve(QEasingCurve.Type.OutCubic)
            slide.setEndValue(final)
            slide.finished.connect(lambda: page.move(final))
            slide.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _on_page_switched(self, index: int) -> None:
        self._fade_page_in(index)
        self._fit_height()
        if index == self._memory_page_index:
            self._load_memories()  # 窗口开着的时候也可能聊出新的记忆：翻过来就重新读

    def _fit_height(self, _index: int = -1) -> None:
        """窗口高度收紧到当前页需要的位置：设置窗口不该被拉出一大片空白。

        QStackedLayout 的 sizeHint 和 QTabWidget 一样取「所有页的最大值」（为了
        让窗口不跳），直接用会让矮页下面空一大块——所以手动算：当前页的高，
        和侧栏、窗口下限取 max，再加上状态条。
        """
        page = self._content.currentWidget()
        chrome = self._statusbar.sizeHint().height()
        body = max(
            page.sizeHint().height() if page is not None else 0,
            SIDEBAR_MIN,
            MIN_WINDOW_HEIGHT - chrome,
        )
        self.setFixedHeight(body + chrome)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self._first_show:
            return
        self._first_show = False
        self._fit_height()  # 字体和样式到此刻才真正定下来，高度再校一遍
        self._slide_pill(animate=False)  # 选中胶囊就地落位
        self._refresh_companion()  # 相伴情况是会变的：每次打开都重新读一遍
        self._load_memories()  # 记忆也是
        if self._nav_buttons:  # 焦点管理：打开后键盘直接可用，不用先点一下
            self._nav_buttons[0].setFocus()
        target = self.geometry()
        fade = QVariantAnimation(self)
        fade.setDuration(OPEN_MS)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        fade.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))
        fade.finished.connect(lambda: self.setWindowOpacity(1.0))
        rise = QPropertyAnimation(self, b"pos")
        rise.setDuration(OPEN_MS)
        rise.setEasingCurve(QEasingCurve.Type.OutCubic)
        rise.setStartValue(target.topLeft() + QPoint(0, 8))
        rise.setEndValue(target.topLeft())
        self.setWindowOpacity(0.0)
        fade.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        rise.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    # ------------------------------------------------------------ 常规页
    def _general_page(self, config: AppConfig, muted: bool) -> QWidget:
        supported = platform.autostart_supported()
        self.autostart = _Switch(supported and platform.autostart_enabled())
        # 开机自启的状态以系统里的事实为准，不经过配置文件
        self.autostart.setEnabled(supported)
        self.autostart.toggled.connect(self._on_autostart)
        self.sound = _Switch(not muted)
        self.sound.toggled.connect(lambda _on: self._queue_save())
        # 音量：叫声和呼噜声的大小。滑块不跟着「叫声」开关置灰——先把音量调好再打开也行
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(round(config.sound.volume * 100))
        self.volume.setSingleStep(1)
        self.volume.setPageStep(10)
        self.volume.setFixedWidth(SLIDER_WIDTH)
        self._put(self.volume.setAccessibleName, "volume")
        self.volume_label = QLabel()
        sound_ctl = QWidget()
        sound_row = QHBoxLayout(sound_ctl)
        sound_row.setContentsMargins(0, 0, 0, 0)
        sound_row.setSpacing(10)
        sound_row.addWidget(self.volume)
        sound_row.addWidget(self.volume_label)
        sound_row.addWidget(self.sound)
        # 只摆数字，不走 _show_volume：那一个会进保存队列，窗口一打开就白写一次盘
        self.volume_label.setText(f"{self.volume.value()} %")
        self.volume.valueChanged.connect(self._show_volume)

        self.language = QComboBox()
        for value, label in self._language_choices():
            self.language.addItem(label, value)
        index = self.language.findData(config.ui.language)
        self.language.setCurrentIndex(index if index >= 0 else 0)
        self.language.currentIndexChanged.connect(self._on_language)
        # 「自动（跟随系统）」是文案要跟着语言换；语言名本身是母语名，不换
        self._put(lambda text: self.language.setItemText(0, text), "language_auto")

        page, box = self._page()
        self._sect(box, "sect_language", first=True)
        lang_ctl = QWidget()
        lang_row = QHBoxLayout(lang_ctl)
        lang_row.setContentsMargins(0, 0, 0, 0)
        lang_row.addWidget(self.language)
        self._rows(
            box,
            self._row("language", lang_ctl),
            self._row_block("sound", sound_ctl, "volume_hint"),
        )
        self._sect(box, "sect_launch")
        self._rows(
            box,
            self._row("autostart", self.autostart, hint_key=self._autostart_hint_key(supported)),
        )
        files_ctl = QWidget()
        files_row = QHBoxLayout(files_ctl)
        files_row.setContentsMargins(0, 0, 0, 0)
        files_row.setSpacing(8)
        open_dir = QPushButton()
        open_dir.clicked.connect(self._open_home)
        files_row.addWidget(open_dir)
        self._put(open_dir.setText, "open_home")
        if self._diagnose is not None:
            diagnose = QPushButton()
            diagnose.clicked.connect(self._run_diagnose)
            files_row.addWidget(diagnose)
            self._put(diagnose.setText, "diagnose")
        self._rows(box, self._row("files", files_ctl))

        # 陪伴与节日：节日彩蛋一个开关全关；相伴情况只是一行小字，不做进度条
        self.festivals = _Switch(config.behavior.festivals_enabled)
        self.festivals.toggled.connect(lambda _on: self._queue_save())
        companion_ctl = self._companion_ctl()
        self._sect(box, "sect_companion")
        self._rows(
            box,
            self._row("settings_festivals", self.festivals, hint_key="settings_festivals_desc"),
        )
        if companion_ctl is not None:
            self._rows(box, self._row("companion", companion_ctl))

        self.update_auto = _Switch(config.update.auto_check)
        self.update_auto.toggled.connect(lambda _on: self._queue_save())
        self.update_result = QLabel()
        self.update_result.setTextFormat(Qt.TextFormat.RichText)
        self.update_result.setOpenExternalLinks(True)
        self._put(self.update_result.setText, "update_current", version=VERSION)
        self.update_btn = QPushButton()
        self._put(self.update_btn.setText, "update_check")
        self.update_btn.clicked.connect(self._on_update_check)
        update_ctl = QWidget()
        update_row = QHBoxLayout(update_ctl)
        update_row.setContentsMargins(0, 0, 0, 0)
        update_row.setSpacing(8)
        update_row.addWidget(self.update_result, 1)
        update_row.addWidget(self.update_btn)
        self._sect(box, "sect_update")
        self._rows(
            box,
            self._row("update_auto", self.update_auto, hint_key="update_auto_hint"),
            self._row("update_status", update_ctl),
        )
        box.addStretch(1)
        return page

    def _companion_ctl(self) -> Optional[QWidget]:
        """「相伴」那一行右边的内容：阶段和天数的一行小字，外加打开陪伴卡的按钮。
        没人提供相伴情况（比如单独打开设置窗口做测试）就不显示。"""
        if self._companion is None:
            return None
        ctl = QWidget()
        row = QHBoxLayout(ctl)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self._companion_text = QLabel("")
        self._companion_text.setStyleSheet(f"color: {HINT};")
        row.addWidget(self._companion_text)
        if self._show_card is not None:
            card = QPushButton()
            card.clicked.connect(self._show_card)
            self._put(card.setText, "menu_companion_card")
            row.addWidget(card)
        self._refresh_companion()
        return ctl

    def _refresh_companion(self) -> None:
        """重新问一遍此刻的相伴情况（打开设置、换语言之后）。"""
        if self._companion is None:
            return
        try:
            info = self._companion()
        except Exception:  # noqa: BLE001 - 只是一行小字，拿不到就不显示
            info = None
        if not info:
            self._companion_text.setText("")
            return
        stage, days, hours = info
        self._companion_text.setText(
            i18n.tr("companion_value", stage=stage, days=days, hours=hours)
        )

    def _show_volume(self, value: int) -> None:
        """滑块动一下：旁边的百分数立刻跟着换，落盘照旧等半秒。"""
        self.volume_label.setText(f"{value} %")
        self._queue_save()

    # ------------------------------------------------------------ 资源包页
    def _packs_page(self, config: AppConfig) -> QWidget:
        """主目录 packs/ 下的资源包逐个开关。包名和说明是包内数据，不走 i18n。

        资源包是内容不是配置，单独一页——这里以后是包详情、内容摘要、
        官方市场入口的落脚处。
        """
        from deskling import packs

        self._pack_switches: dict = {}
        page, box = self._page()
        self._sect(box, "sect_packs", first=True)
        infos = sorted(packs.scan(self._home), key=lambda p: p.id)
        enabled = set(config.packs.enabled)
        rows = []
        for info in infos:
            sw = _Switch(info.id in enabled)
            sw.toggled.connect(lambda _on, pid=info.id: self._queue_save())
            self._pack_switches[info.id] = sw
            rows.append(self._pack_row(info, sw))
        if not infos:
            rows.append(self._hint_row("packs_empty"))
        open_dir = QPushButton()
        open_dir.clicked.connect(self._open_packs_dir)
        self._put(open_dir.setText, "packs_open_dir")
        self._rows(box, *rows, self._row("packs", open_dir, hint_key="packs_hint"))
        box.addStretch(1)
        return page

    def _open_packs_dir(self) -> None:
        """打开包目录。目录还没建就顺手建出来——这个按钮的语义就是「我要往
        这里放包」，不该让用户自己去主目录里手动建文件夹。"""
        from deskling import packs

        target = packs.packs_dir(self._home)
        target.mkdir(parents=True, exist_ok=True)
        platform.open_file(target)

    def _pack_row(self, info, ctl: QWidget) -> QFrame:
        """资源包列表的一行：emoji + 显示名（左），说明小字，开关（右）。"""
        frame = QFrame(objectName="row")
        row = QHBoxLayout(frame)
        row.setContentsMargins(0, 7, 0, 7)
        row.setSpacing(16)
        cell = QVBoxLayout()
        cell.setSpacing(1)
        title = QLabel(f"{info.emoji} {info.display(i18n.language()) or info.id}")
        cell.addWidget(title)
        if info.description:
            hint = QLabel(info.description)
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            cell.addWidget(hint)
        row.addLayout(cell, 1)
        row.addWidget(ctl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return frame

    def packs_enabled(self) -> tuple:
        """按界面开关的当前状态拼 enabled 清单（按包 id 排序，保持稳定）。"""
        return tuple(
            pid for pid in sorted(self._pack_switches) if self._pack_switches[pid].isChecked()
        )

    def _hint_row(self, key: str) -> QFrame:
        """一整行说明小字，跟在几行设置后面当脚注。"""
        frame, row = self._bare_row()
        hint = self._note("")
        row.addWidget(hint, 1)
        self._put(hint.setText, key)
        return frame

    @staticmethod
    def _autostart_hint_key(supported: bool) -> str:
        if not supported:
            return "autostart_unsupported"
        name = platform.platform_name()
        return {
            "macos": "autostart_hint_macos",
            "windows": "autostart_hint_windows",
        }.get(name, "autostart_hint_linux")

    @staticmethod
    def _language_choices() -> Tuple[Tuple[str, str], ...]:
        from deskling.core.i18n import EN, ZH

        return (("auto", i18n.tr("language_auto")), (ZH, "简体中文"), (EN, "English"))

    def current_language(self) -> str:
        return self.language.currentData()

    # ------------------------------------------------------------ 作息页
    def _rhythm_page(self, config: AppConfig) -> QWidget:
        page, box = self._page()

        self.nap_min = self._spin(3, 3600, config.sleep.auto_min, "unit_sec")
        self.nap_max = self._spin(3, 3600, config.sleep.auto_max, "unit_sec")
        self.idle_sleep = self._spin(0, 86400, config.sleep.idle_sleep_sec, "unit_sec")
        self.nap_chance = self._spin(0, 100, round(config.behavior.nap_chance * 100))
        self.nap_chance.setSuffix(" %")  # 百分号是符号，不随语言变
        self.call_interval = self._spin(0, 86400, config.behavior.random_call_interval, "unit_sec")
        for spin in (
            self.nap_min,
            self.nap_max,
            self.idle_sleep,
            self.nap_chance,
            self.call_interval,
        ):
            spin.valueChanged.connect(lambda _v: self._queue_save())

        pair = QWidget()
        pair_row = QHBoxLayout(pair)
        pair_row.setContentsMargins(0, 0, 0, 0)
        pair_row.setSpacing(6)
        pair_row.addWidget(self.nap_min)
        dash = QLabel("–")
        dash.setStyleSheet(f"color: {HINT};")
        pair_row.addWidget(dash)
        pair_row.addWidget(self.nap_max)

        self._sect(box, "sect_naps", first=True)
        self._rows(
            box,
            self._row("nap_duration", pair),
            self._row("idle_sleep", self.idle_sleep, hint_key="idle_sleep_hint"),
        )
        self._sect(box, "sect_murmurs")
        self._rows(
            box,
            self._row("nap_chance", self.nap_chance),
            self._row("call_interval", self.call_interval, hint_key="call_interval_hint"),
        )

        # 深夜作息：过了点它自己犯困。关掉之后深夜和白天一样，两个时间留着不删
        behavior = config.behavior
        self.bedtime = _Switch(behavior.bedtime_enabled)
        self.bedtime.toggled.connect(self._on_bedtime_toggled)
        self.bedtime_weekday = self._time_edit(behavior.bedtime_weekday, BEDTIME_FALLBACK[0])
        self.bedtime_weekend = self._time_edit(behavior.bedtime_weekend, BEDTIME_FALLBACK[1])
        # 说明跟在标签下面（和「登录系统时自动启动」同一行同一种摆法）；
        # 讲的是两个时间的那些话，跟在两个时间后面
        self._sect(box, "sect_bedtime")
        self._rows(box, self._row("bedtime", self.bedtime, hint_key="bedtime_hint"))
        self._bedtime_rows = (
            self._row("bedtime_weekday", self.bedtime_weekday),
            self._row("bedtime_weekend", self.bedtime_weekend),
        )
        self._rows(box, *self._bedtime_rows, self._hint_row("bedtime_note"))
        self._set_rows_enabled(self._bedtime_rows, self.bedtime.isChecked())
        box.addStretch(1)
        return page

    def _on_bedtime_toggled(self, on: bool) -> None:
        self._set_rows_enabled(self._bedtime_rows, on)
        self._queue_save()

    # ------------------------------------------------------------ 陪伴页
    def _company_page(self, config: AppConfig) -> QWidget:
        """它怎么陪你：话说多满、什么时候闭嘴、你专注时怎样、番茄钟。"""
        behavior = config.behavior
        page, box = self._page()

        # 说话的分寸
        self.hourly_budget = self._spin(0, 20, behavior.hourly_line_budget, "unit_lines")
        self.hourly_budget.valueChanged.connect(lambda _v: self._queue_save())
        self.line_dedup = _Switch(behavior.line_dedup_enabled)
        self.line_dedup.toggled.connect(lambda _on: self._queue_save())
        self._sect(box, "sect_restraint", first=True)
        self._rows(
            box,
            self._row("set_hourly_budget", self.hourly_budget, hint_key="set_hourly_budget_hint"),
            self._row("set_line_dedup", self.line_dedup),
        )

        # 免打扰时段：开关关着时两个键存空串。时间框里始终有一个时刻，
        # 所以刚打开时如果原来没存过，落盘的就是 22:00 ~ 08:00
        quiet_on = bool(behavior.quiet_hours_start and behavior.quiet_hours_end)
        self.quiet = _Switch(quiet_on)
        self.quiet.toggled.connect(self._on_quiet_toggled)
        self.quiet_start = self._time_edit(behavior.quiet_hours_start, QUIET_DEFAULT[0])
        self.quiet_end = self._time_edit(behavior.quiet_hours_end, QUIET_DEFAULT[1])
        self._sect(box, "sect_quiet")
        self._rows(box, self._row("set_quiet", self.quiet, hint_key="set_quiet_hint"))
        self._quiet_rows = (
            self._row("set_quiet_start", self.quiet_start),
            self._row("set_quiet_end", self.quiet_end),
        )
        self._rows(box, *self._quiet_rows, self._hint_row("set_quiet_note"))
        self._set_rows_enabled(self._quiet_rows, quiet_on)

        # 专注与陪伴
        self.focus_mode = _Switch(behavior.focus_mode)
        self.focus_mode.toggled.connect(lambda _on: self._queue_save())
        self.return_ritual = _Switch(behavior.return_ritual)
        self.return_ritual.toggled.connect(lambda _on: self._queue_save())
        self.pomodoro_work = self._spin(5, 120, config.pomodoro.work_min, "unit_min")
        self.pomodoro_break = self._spin(1, 60, config.pomodoro.break_min, "unit_min")
        for spin in (self.pomodoro_work, self.pomodoro_break):
            spin.valueChanged.connect(lambda _v: self._queue_save())
        self._sect(box, "sect_focus")
        self._rows(
            box,
            self._row("set_focus", self.focus_mode, hint_key="set_focus_hint"),
            self._row("set_return_ritual", self.return_ritual),
            self._row("set_pomodoro_work", self.pomodoro_work),
            self._row("set_pomodoro_break", self.pomodoro_break),
            self._hint_row("set_pomodoro_hint"),
        )
        box.addStretch(1)
        return page

    def _on_quiet_toggled(self, on: bool) -> None:
        self._set_rows_enabled(self._quiet_rows, on)
        self._queue_save()

    # ------------------------------------------------------------ 记忆页
    def _memory_page(self, config: AppConfig) -> QWidget:
        """它记住了你的什么。记忆不在配置里，列表从调用方的回调拿；没人给就只有开关。"""
        page, box = self._page()
        self.memory = _Switch(config.behavior.memory_enabled)
        self.memory.toggled.connect(self._on_memory_toggled)

        # 说明跟在标签下面，和「登录系统时自动启动」那一行同一种摆法；
        # 开着关着说的话不一样，所以从行里把那行小字找出来留给 _sync_memory_state 换
        self._sect(box, "sect_memory", first=True)
        head = self._row("set_memory", self.memory, hint_key="set_memory_hint")
        self._memory_hint = head.findChild(QLabel, "hint")
        box.addWidget(head)

        self._memory_items: List[Tuple[str, str, str]] = []
        self._memory_rows: List[QWidget] = []
        self._memory_list: Optional[_MemoryList] = None
        self._forget_all: Optional[QPushButton] = None
        if self._memories_fn is not None:
            self._memory_list = _MemoryList(self._fit_height, page)
            box.addSpacing(10)
            box.addWidget(self._memory_list)
            if self._clear_memories is not None:
                foot = QHBoxLayout()
                foot.setContentsMargins(0, 8, 0, 0)
                foot.addStretch(1)
                self._forget_all = QPushButton()
                self._forget_all.clicked.connect(self._on_forget_all)
                self._put(self._forget_all.setText, "memory_forget_all")
                foot.addWidget(self._forget_all)
                box.addLayout(foot)
        box.addStretch(1)
        self._sync_memory_state()
        self._render_memories()
        self._load_memories()
        return page

    def _on_memory_toggled(self, on: bool) -> None:
        self._sync_memory_state()
        self._queue_save()

    def _sync_memory_state(self) -> None:
        """开关开着：说明「只存本地、随时能删」；关着：说明不再记新的，列表淡下去。"""
        on = self.memory.isChecked()
        self._memory_hint.setText(i18n.tr("set_memory_hint" if on else "set_memory_hint_off"))
        if self._memory_list is not None:
            self._memory_list.setEnabled(on)

    def _load_memories(self) -> None:
        """问一遍它记住了什么，再重画列表。问不到就保持原样，窗口不受影响。"""
        if self._memories_fn is None:
            return
        try:
            items = list(self._memories_fn() or [])
        except Exception:  # noqa: BLE001 - 记忆拿不到不该把设置窗口带崩
            log.exception("读取记忆列表时出错")
            self._fail_status(i18n.tr("memory_read_failed"))
            return
        self._render_memories(items)

    def _render_memories(self, items: Optional[List[Tuple[str, str, str]]] = None) -> None:
        """把列表重画一遍。没给 ``items`` 就用上次拿到的（换语言时用）。"""
        if self._memory_list is None:
            return
        if items is not None:
            self._memory_items = [(str(mid), kind, text) for mid, kind, text in items]
        for row in self._memory_rows:
            self._memory_list.box.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._memory_rows.clear()
        rows = [self._memory_row(*item) for item in self._memory_items]
        if not rows:
            empty, empty_row = self._bare_row()
            empty_row.addWidget(self._note(i18n.tr("memory_empty")), 1)
            rows.append(empty)
        for row in rows:
            self._memory_list.box.addWidget(row)
        self._memory_rows = rows
        if self._forget_all is not None:
            self._forget_all.setVisible(bool(self._memory_items))
        self._align_tags()
        self._memory_list.fit_height()

    def _memory_row(self, memory_id: str, kind: str, content: str) -> QFrame:
        """一条记忆：类型小牌 + 内容 + 「忘掉」。文案不进重译表——换语言时整张表重画。"""
        frame, row = self._bare_row()
        row.setSpacing(12)
        # 内容长了会折成好几行：小牌和按钮都留在行的中间，不跟着内容被拉长
        center = Qt.AlignmentFlag.AlignVCenter
        tag = QLabel(i18n.tr(MEMORY_KIND_KEYS.get(kind, "memory_kind_fact")))
        tag.setObjectName("tag")
        row.addWidget(tag, 0, center)
        text = QLabel(content)
        text.setWordWrap(True)
        row.addWidget(text, 1, center)
        if self._forget_memory is not None:
            button = QPushButton(i18n.tr("memory_forget"))
            button.clicked.connect(lambda _checked=False, mid=memory_id: self._on_forget(mid))
            row.addWidget(button, 0, center)
        return frame

    def _align_tags(self) -> None:
        """四种类型的小牌取一样宽，内容那一列才对得齐（英文里 Name 比 To-do 短）。

        小牌的宽度是样式表给的，得等行摆进列表、窗口也显示出来之后才量得准，
        所以用四个临时的小牌问一遍当前语言里最宽的词，再把所有小牌拉到那么宽。
        窗口还没显示时样式表管不到，量出来偏窄，那就不动——显示时列表会重画一遍。
        """
        tags = [tag for row in self._memory_rows for tag in row.findChildren(QLabel, "tag")]
        if not tags or not self.isVisible():
            return
        widest = 0
        for key in MEMORY_KIND_KEYS.values():
            probe = QLabel(i18n.tr(key), self._memory_list)
            probe.setObjectName("tag")
            widest = max(widest, probe.sizeHint().width())
            probe.deleteLater()
        for tag in tags:
            tag.setMinimumWidth(widest)

    def _on_forget(self, memory_id: str) -> None:
        if self._forget_memory is None:
            return
        try:
            self._forget_memory(memory_id)
        except Exception:  # noqa: BLE001 - 删不掉只在状态条里说一声
            log.exception("忘掉一条记忆时出错")
            self._fail_status(i18n.tr("memory_delete_failed"))
            return
        self._load_memories()
        self._flash_saved(i18n.tr("memory_forgotten"))

    def _on_forget_all(self) -> None:
        """「全部忘掉」：先问一句，点了确认才真的清。"""
        if self._clear_memories is None or not self._memory_items:
            return
        if not _confirm(
            self, "memory_forget_all_title", "memory_forget_all_text", "memory_forget_all"
        ):
            return
        try:
            self._clear_memories()
        except Exception:  # noqa: BLE001
            log.exception("清空记忆时出错")
            self._fail_status(i18n.tr("memory_delete_failed"))
            return
        self._load_memories()
        self._flash_saved(i18n.tr("memory_forgotten_all"))

    # ------------------------------------------------------------ AI 页
    def _ai_page(self, config: AppConfig) -> QWidget:
        page, box = self._page()

        # 地址和模型摆出存好的值，看得见才敢确认它存了；清空框就沿用配置里的值
        # （values 里回退），灰色提示词只在空框时露出来
        self.api_base = QLineEdit(config.ai.api_base)
        self.api_base.setClearButtonEnabled(True)
        self.api_base.setFixedWidth(280)
        self.api_base.editingFinished.connect(self._queue_save)
        self._put(self.api_base.setPlaceholderText, "api_base_hint")
        self.model = QLineEdit(config.ai.model)
        self.model.setFixedWidth(280)
        self.model.editingFinished.connect(self._queue_save)
        self._put(self.model.setPlaceholderText, "model_hint")
        self.api_key = QLineEdit(config.ai.api_key)
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setFixedWidth(280)  # 和接口地址、模型两个框右缘一条线
        self.api_key.textEdited.connect(self._on_key_edited)
        self.api_key.editingFinished.connect(self._queue_save)
        # 显示/隐藏是一颗嵌在框内右端的眼睛按钮，不再占控件列的宽度
        self._show_key_action = QAction(icons.emoji_icon("👁"), "", self.api_key)
        self._show_key_action.setCheckable(True)
        self._show_key_action.toggled.connect(self._on_show_key)
        self.api_key.addAction(self._show_key_action, QLineEdit.ActionPosition.TrailingPosition)

        self.daily_lines = _Switch(config.ai.daily_lines_enabled)
        self.daily_count = self._spin(1, 100, config.ai.daily_lines_count, "unit_lines")
        self.reply_max_chars = self._spin(20, 200, config.ai.reply_max_chars, "unit_chars")
        for spin in (self.daily_count, self.reply_max_chars):
            spin.valueChanged.connect(lambda _v: self._queue_save())
        self.daily_lines.toggled.connect(self.daily_count.setEnabled)
        self.daily_lines.toggled.connect(lambda _on: self._queue_save())
        self.daily_count.setEnabled(config.ai.daily_lines_enabled)
        daily_ctl = QWidget()
        daily_row = QHBoxLayout(daily_ctl)
        daily_row.setContentsMargins(0, 0, 0, 0)
        daily_row.setSpacing(8)
        daily_row.addWidget(self.daily_count)
        daily_row.addWidget(self.daily_lines)

        test = QPushButton()
        test.clicked.connect(self._test_connection)
        self._put(test.setText, "test_connection")
        self.ping_status = QLabel("")
        self.ping_status.setWordWrap(True)
        self.ping_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        test_ctl = QWidget()
        test_row = QHBoxLayout(test_ctl)
        test_row.setContentsMargins(0, 0, 0, 0)
        test_row.setSpacing(12)
        test_row.addWidget(self.ping_status, 1)
        test_row.addWidget(test)

        self._sect(box, "sect_model", first=True)
        self._rows(
            box,
            self._row("api_base", self.api_base),
            self._row("model", self.model),
            self._row("reply_max_chars", self.reply_max_chars),
            self._row_block("api_key", self.api_key, "ai_optional_hint"),
            self._row("daily_lines", daily_ctl),
            self._row_block("test_row", test_ctl, "key_privacy_hint"),
        )
        box.addStretch(1)
        return page

    # ------------------------------------------------------------ 小工具
    def _spin(
        self, lo: int, hi: int, value: float, unit_key: str = "", width: int = FIELD_WIDTH
    ) -> QSpinBox:
        """数字框：没有上下小箭头（皮肤下系统的箭头会退化成黑角），直接键入、滚轮、方向键。

        ``unit_key`` 是单位词条（秒 / 句这些），登记进重译表，换界面语言时后缀跟着换。
        默认宽度装得下「86400 秒」这种最大的常规组合；单位词条更长的（token）自己加宽。
        """
        spin = QSpinBox()
        spin.setRange(lo, hi)
        spin.setValue(int(value))
        spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        spin.setFixedWidth(width)
        spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        if unit_key:
            self._put(lambda text: spin.setSuffix(f" {text}"), unit_key)
        return spin

    def _time_edit(self, value: str, fallback: str) -> _TimeEdit:
        """一个时间框：摆出存好的 "HH:mm"，没存（或写坏了）就摆 ``fallback``。

        改动和数字框一样走半秒防抖再落盘。
        """
        moment = _parse_hhmm(value) or _parse_hhmm(fallback) or QTime(0, 0)
        edit = _TimeEdit(moment)
        edit.timeChanged.connect(lambda _time: self._queue_save())
        return edit

    @staticmethod
    def _quiet_value(edit: _TimeEdit, on: bool) -> str:
        """免打扰的两个时间：开关关着就存空串（配置里用空串表示「没开」）。"""
        return edit.hhmm() if on else ""

    def _avatar(self, character: Optional[str], variant: Optional[str]) -> Optional[QLabel]:
        """用桌宠自己的绘制代码画一张小像。画不出来就不放，别挡着设置本身。"""
        from deskling.characters import get
        from deskling.render.poses import POSES
        from deskling.render.sprites import render_frame

        self._character = character
        try:
            ch = get(character)
            frame = render_frame(ch, ch.variant(variant).id, POSES["idle"][0])
        except Exception:  # noqa: BLE001 - 头像只是装饰
            return None
        image = frame.toImage().scaled(
            72, 56, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(2.0)
        label = QLabel()
        label.setPixmap(pixmap)
        label.setFixedSize(max(1, image.width() // 2), max(1, image.height() // 2))
        return label

    # ------------------------------------------------------------ 即时生效
    def _queue_save(self) -> None:
        """有一项变了：半秒内没再变就落盘（把连续的点按聚成一次写）。"""
        self._save_timer.start()

    def _apply(self) -> None:
        """把界面上的当前值写进配置文件并应用。任何一项改动最终都走到这里。"""
        cfg = self.values()
        changes = settings_values(cfg)
        if self._key_edited:
            changes["ai"]["api_key"] = cfg.ai.api_key
        if not write_config(self._home / paths.CONFIG_FILE, changes):
            self._fail_status(i18n.tr("save_failed"))
            return
        new_config = load_config(self._home)
        try:
            self._on_save(new_config, self.is_muted())
        except Exception:  # noqa: BLE001 - 应用出错也要让人看见
            log.exception("应用新设置时出错")
            self._fail_status(i18n.tr("apply_failed"))
            return
        self._flash_saved()

    def _on_language(self, _index: int) -> None:
        """换语言：先落盘（应用层会把全局语言换过去），再把窗口自己的文案重放一遍。"""
        self._apply()
        self._retranslate()

    def _on_autostart(self, on: bool) -> None:
        """开关机自启：直接对系统生效，不经过配置文件。失败就回滚并说明原因。"""
        if not self.autostart.isEnabled():
            return
        error = platform.set_autostart(on)
        if error:
            self.autostart.blockSignals(True)
            self.autostart.setChecked(not on)
            self.autostart.blockSignals(False)
            self._fail_status(error)
            return
        self._flash_saved()

    def _on_show_key(self, on: bool) -> None:
        """框内的眼睛按钮：睁眼是明文，捂眼是圆点。"""
        self.api_key.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        self._show_key_action.setIcon(icons.emoji_icon("🙈" if on else "👁"))

    def _on_key_edited(self, _text: str) -> None:
        self._key_edited = True

    def _open_home(self) -> None:
        platform.open_file(self._home)

    def _run_diagnose(self) -> None:
        if self._diagnose is None:
            return
        target = self._home / "check-report.txt"
        try:
            target.write_text(self._diagnose() + "\n", encoding="utf-8")
        except OSError:
            log.exception("诊断报告写不进去: %s", target)
            self._fail_status(i18n.tr("diag_write_failed"))
            return
        platform.open_file(target)

    # ------------------------------------------------------------ 检查更新
    def _on_update_check(self) -> None:
        """手动查一次更新。这一步会真的联网，只在用户点按钮时发生。"""
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        self.update_btn.setEnabled(False)
        self._put(self.update_result.setText, "update_checking")
        self._update_worker = UpdateWorker(self)
        self._update_worker.done.connect(self._on_update_done)
        self._update_worker.start()

    def _on_update_done(self, result: object, ok: bool) -> None:
        self.update_btn.setEnabled(True)
        if not ok:
            self._put(self.update_result.setText, "update_failed", reason=str(result))
            return
        if result.has_update:
            self._put(
                self.update_result.setText,
                "update_new",
                version=result.latest,
                url=result.url,
            )
        else:
            self._put(self.update_result.setText, "update_uptodate", version=result.latest)

    def is_muted(self) -> bool:
        return not self.sound.isChecked()

    def values(self) -> AppConfig:
        """按界面上的内容拼出一份新配置。

        以打开窗口那一刻的配置为底（``settings_values``），只拿界面上有的值去盖对应的
        键：配置里以后多出来的项、界面还没跟上的，原样留着，不会被默认值冲掉。
        api_key 来自输入框。最后走 ``config_from_dict``，和读文件是同一套规整与范围。
        """
        lo, hi = sorted((self.nap_min.value(), self.nap_max.value()))
        raw = copy.deepcopy(settings_values(self._original))
        raw["ai"].update(
            api_base=self.api_base.text().strip() or self._original.ai.api_base,
            model=self.model.text().strip() or self._original.ai.model,
            api_key=self.api_key.text().strip(),
            reply_max_chars=self.reply_max_chars.value(),
            daily_lines_enabled=self.daily_lines.isChecked(),
            daily_lines_count=self.daily_count.value(),
        )
        raw["sleep"].update(auto_min=lo, auto_max=hi, idle_sleep_sec=float(self.idle_sleep.value()))
        quiet_on = self.quiet.isChecked()
        raw["behavior"].update(
            nap_chance=self.nap_chance.value() / 100.0,
            random_call_interval=float(self.call_interval.value()),
            festivals_enabled=self.festivals.isChecked(),
            hourly_line_budget=self.hourly_budget.value(),
            line_dedup_enabled=self.line_dedup.isChecked(),
            quiet_hours_start=self._quiet_value(self.quiet_start, quiet_on),
            quiet_hours_end=self._quiet_value(self.quiet_end, quiet_on),
            focus_mode=self.focus_mode.isChecked(),
            return_ritual=self.return_ritual.isChecked(),
            bedtime_enabled=self.bedtime.isChecked(),
            bedtime_weekday=self.bedtime_weekday.hhmm(),
            bedtime_weekend=self.bedtime_weekend.hhmm(),
            memory_enabled=self.memory.isChecked(),
        )
        raw["ui"]["language"] = self.current_language()
        raw["update"]["auto_check"] = self.update_auto.isChecked()
        raw["packs"]["enabled"] = list(self.packs_enabled())
        raw["sound"]["volume"] = self.volume.value() / 100.0
        raw["pomodoro"].update(
            work_min=self.pomodoro_work.value(), break_min=self.pomodoro_break.value()
        )
        return config_from_dict(raw, env={})

    # ------------------------------------------------------------ 测试连接
    def _test_connection(self) -> None:
        if self._ping is not None and self._ping.isRunning():
            return
        cfg = self.values()
        if not cfg.ai.configured:
            self.ping_status.setText(i18n.tr("need_key"))
            self.ping_status.setStyleSheet(f"color: {ERROR};")
            return
        self.ping_status.setText(i18n.tr("connecting"))
        self.ping_status.setStyleSheet("")
        self._ping = PingWorker(cfg.ai)
        self._ping.done.connect(self._on_ping)
        self._ping.start()

    def _on_ping(self, message: str, ok: bool) -> None:
        self.ping_status.setText(message)
        self.ping_status.setStyleSheet("" if ok else f"color: {ERROR};")

    # ------------------------------------------------------------ 关闭
    def closeEvent(self, event) -> None:
        if self._ping is not None and self._ping.isRunning():
            self._ping.wait(1500)
        super().closeEvent(event)

    def reject(self) -> None:
        if self._ping is not None and self._ping.isRunning():
            self._ping.wait(1500)
        super().reject()

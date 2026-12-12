"""设置窗口：像 macOS 系统设置那样组织——左边分类导航（常规 / 作息 / 专注 / 陪伴 /
记忆 / AI 对话 / 资源包 / 集成 / 快捷键 / 高级），右边一行一行「左标签、右控件」。没有保存按钮：
任何一项改动立刻写进 config.json 并应用（文本框在回车或失焦时落盘，数字框的连续点按会在
半秒内聚成一次写）。保存的反馈放在窗口底部的状态条里，出错也在那里说清楚。

配置里的每一项在这里都有一行（或者列在「在别处改」的表里，见 CHANGED_ELSEWHERE），
由 tests/test_settings.py 和配置清单对账。侧栏顶上有个搜索框：打一个词，各页里对得上的
行搬到一页里，清空就各回各位。「高级」页能把配置导出成一份文件、再导入回来。
「集成」页的零件在 ``ui/integrations.py``：每条内置集成一块，下面是它问你什么。

观感是设计提案里的 B 方向（build/ui-proposals.html）：暖白侧栏、白内容区、
细分隔的行、暖橘做唯一的动作色。开关和侧栏导航是自绘的（三个平台长得
一致），数字框、下拉、按钮这些仍交给系统形态。

按「Configure 面」的规矩做：低装饰、信息摆整齐、保存状态清楚。状态切换有
连续过渡（docs/design/PRINCIPLES.md）：开关的圆点滑动 160 毫秒，随时可打断。

保存时以打开窗口那一刻的配置为底（``settings_values``），只拿界面上的值去盖
对应的键：以后配置里多了一项、界面还没跟上，它也不会被默认值悄悄冲掉。

窗口自己跟着界面字号走：字体走 ``fonts.ui_font``，样式表一律走 ``fonts.set_scaled_style``
（里面写死的 px 会按当前档位换算）。换档由应用层改全局字号，这里在 ``_apply`` 里
前后各读一次倍数，变了就自己刷一遍。一页的内容比屏幕还高时，页面在内容区里滚
（每页都包在一个 ``_PageScroll`` 里），窗口不会被撑到屏幕外面去。
"""

from __future__ import annotations

import contextlib
import copy
import json
import logging
import math
import re
from pathlib import Path
from typing import (
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
    Type,
)

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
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
from PySide6.QtGui import QAction, QColor, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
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
from deskling.ai import providers
from deskling.ai.client import AIError, test_connection
from deskling.behavior.personality import AXES, MAX_OFFSET, Personality, describe
from deskling.core import i18n, paths
from deskling.core.config import (
    AppConfig,
    ConfigImportError,
    ImportPlan,
    Whole,
    apply_import,
    auto_extra_body,
    config_from_dict,
    export_settings,
    is_placeholder,
    load_config,
    plan_import,
    read_import_file,
    settings_values,
    write_config,
    write_export,
)
from deskling.plugins.base import Integration, Status
from deskling.ui import fonts, hotkeys, icons
from deskling.ui.fonts import set_scaled_style, ui_font
from deskling.ui.integrations import SettingField, permissions_line, state_line
from deskling.ui.screens import screen_of
from deskling.ui.update import UpdateWorker

log = logging.getLogger(__name__)

# (新配置, 是否静音)。任何一项改动落盘之后调用，让正在运行的桌宠立刻按新设置来。
OnSave = Callable[[AppConfig, bool], None]
# 一项配置：(配置文件里的段, 键)。
SettingKey = Tuple[str, str]
# 记忆页的三个回调：(id, 类型, 内容) 的列表、忘掉一条、全部忘掉。记忆不在配置里，
# 由调用方给它：窗口只管显示和转达，不知道存在哪。
MemoryList = Callable[[], Sequence[Tuple[str, str, str]]]
MemoryForget = Callable[[str], None]
MemoryClear = Callable[[], None]
# 性格：{轴 id: 偏移}，三根轴都有；调回默认，返回之前有没有偏移。
PersonalityReader = Callable[[], Dict[str, float]]
PersonalityReset = Callable[[], bool]
# 对话记录：文件里一共几条；清空，返回成没成。记录不在配置里，由调用方给它。
ChatHistoryCount = Callable[[], int]
ChatHistoryClear = Callable[[], bool]
# 全局快捷键：这个系统能不能登记；上一次登记没登记上的 {动作 id: 原因码}。
HotkeysSupported = Callable[[], bool]
HotkeyFailures = Callable[[], Dict[str, str]]


# 集成：设置窗口只读宿主的名单和此刻的状态（PluginHost 就是这样的一个）。开关和你答的
# 东西不走宿主，照别的设置一样落进 config.json，再由应用层交给宿主
class IntegrationSource(Protocol):
    @property
    def known(self) -> Tuple[Type[Integration], ...]: ...

    def status(self, plugin_id: str) -> Status: ...


PAGE_WIDTH = 640
SIDEBAR_WIDTH = 184
# 窗口高度跟当前页走，再矮也不低于这个值，免得换页时跳得太狠。侧栏自己（小像 + 搜索框 +
# 分类）比这还高的时候跟着侧栏走，见 _fit_height
MIN_WINDOW_HEIGHT = 420
# 窗口最高到屏幕可用区域的上下沿各留这么多（标题栏加一点空隙）；问不到屏幕多大时
# 用这个数当上限——小笔记本的屏幕也放得下。超出的部分在页面里滚。
SCREEN_MARGIN = 96
FALLBACK_SCREEN_HEIGHT = 720

# 侧栏的分类，从上到下。页面的顺序必须和它一致（内容区用同一个下标取页）。
NAV_ITEMS = (
    ("tab_general", "⚙️"),
    ("tab_rhythm", "⏱️"),
    ("tab_focus", "🎯"),
    ("tab_company", "🍵"),
    ("tab_memory", "🧠"),
    ("tab_ai", "💬"),
    ("tab_packs", "🧩"),
    ("tab_plugins", "🔌"),
    ("tab_hotkeys", "⌨️"),
    ("tab_advanced", "🔧"),
)

# 不在这个窗口里改、在别的地方改的配置项。每项是 ((段, 键), 「在哪儿改」的词条, 说明的词条)。
#
# 配置里的每一项要么是某一行的 ``keys=``（见 _row），要么列在这张表里，两条路都没有的
# 就是「只能手改 JSON」——tests/test_settings.py 拿它和 config.persisted_keys() 对账。
# 在托盘菜单、右键菜单里加了一个开关、不想在设置里再摆一个同样的控件时，就在这里补一行：
# 两个词条中英文都要写，再到那份测试的 SAMPLE 里补一个样例值。「高级」页会把这张表
# 原样列出来给人看，所以说明里要写清楚去哪儿改。
# 小窝的几项在桌宠右键菜单的「小窝」里改，设置窗口不碰它们：那个菜单开着的时候这边
# 也会存设置，两边都管的话，这边存的会把那边刚改的盖回去
CHANGED_ELSEWHERE: Tuple[Tuple[SettingKey, str, str], ...] = tuple(
    (("home", key), "set_elsewhere_home", "set_elsewhere_home_why")
    for key in ("enabled", "hidden", "screen", "corner")
)

EXPORT_FILE_NAME = "deskling-config.json"  # 导出配置时默认的文件名
BACKUP_FILE_NAME = "deskling.desklingbak"  # 备份时默认的文件名（扩展名见 state/backup.py）
# 导入结果里最多列几个键，再多的只报个数
IMPORT_LISTED = 8
# 资源包的启用清单：包列表里每个开关管的都是这一项
PACK_ENABLED = (("packs", "enabled"),)
# 集成的开关清单，和你告诉各条集成的那几样（集成页每块的标题行、它问你的每一样）
PLUGIN_ENABLED = (("plugins", "enabled"),)
PLUGIN_SETTINGS = (("plugins", "settings"),)
# 免打扰的开关和时间框、就寝的两个时间框：一行管着一项，各写各的
QUIET_START = ("behavior", "quiet_hours_start")
QUIET_END = ("behavior", "quiet_hours_end")
BEDTIME_WEEKDAY = ("behavior", "bedtime_weekday")
BEDTIME_WEEKEND = ("behavior", "bedtime_weekend")

# 免打扰时段刚打开、又还没存过时间时给的建议值；就寝时间在读不出存好的值时兜底
QUIET_DEFAULT = ("22:00", "08:00")
BEDTIME_FALLBACK = ("23:30", "00:30")
FIELD_WIDTH = 84  # 数字框、时间框的统一宽度，右缘才对得齐
MAX_TOKENS_WIDTH = 112  # 回复预算的数字框：装得下「8192 tokens」，大字号下也不挤
SLIDER_WIDTH = 132  # 音量滑块的长度
MEMORY_LIST_MAX = 264  # 记忆列表最高这么高，再多的在列表里滚
# 记忆的类型 -> 行首那枚类型小牌的词条
MEMORY_KIND_KEYS = {
    "name": "memory_kind_name",
    "todo": "memory_kind_todo",
    "preference": "memory_kind_preference",
    "fact": "memory_kind_fact",
}
# 全局快捷键的动作：(动作 id, 行标签的词条)。动作 id 和配置里 hotkeys 段的键一致。
HOTKEY_ACTIONS = (
    ("come", "set_hotkey_come"),
    ("pat", "set_hotkey_pat"),
    ("chat", "set_hotkey_chat"),
    ("mute", "set_hotkey_mute"),
    ("palette", "set_hotkey_palette"),
)
# 系统或别的程序常占着的组合键。不拦人：写到了才在那一行下面提一句。
# 写法照 parse_combo 认的来（Opt、Cmd、Win 都认），比较之前会先归一化。
TAKEN_SHORTCUTS = {
    "macos": (
        "Ctrl+Space",
        "Ctrl+Alt+Space",
        "Cmd+Space",
        "Cmd+Opt+D",
        "Ctrl+Cmd+Q",
        "Ctrl+Cmd+Space",
        "Cmd+Shift+3",
        "Cmd+Shift+4",
        "Cmd+Shift+5",
    ),
    "windows": (
        "Win+D",
        "Win+E",
        "Win+L",
        "Win+X",
        "Win+V",
        "Win+I",
        "Win+A",
        "Win+S",
        "Win+Shift+S",
        "Win+Alt+R",
    ),
}
COMBO_WIDTH = 180  # 组合键输入框的宽度，装得下「Ctrl+Alt+Shift+D」
BAR_WIDTH = 220  # 性格小条的长度（圆点到两端各留一点）
BAR_HEIGHT = 16
BAR_DOT = 10  # 圆点直径
# 界面字号的三档：(配置里的值, 词条)
TEXT_SIZE_CHOICES = (("s", "set_text_size_s"), ("m", "set_text_size_m"), ("l", "set_text_size_l"))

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
PLUGIN_STATE_DELAY_MS = 1500  # 存完设置，隔这么久再看一眼每条集成「现在怎么样」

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

# 状态条的三个样子。都从 set_scaled_style 走，字号跟着界面档位换。
STATUS_CSS = f"color: {HINT}; font-size: 12px;"
STATUS_OK_CSS = "color: #3e6b46; font-size: 12px;"
STATUS_ERROR_CSS = f"color: {ERROR}; font-size: 12px;"
# 快捷键那一行下面的小字：没事和「常被占用」的提醒是说明灰，真设不上的用暗红
NOTE_CSS = f"color: {HINT}; font-size: 12px;"
NOTE_ERROR_CSS = f"color: {ERROR}; font-size: 12px;"
# 资源包那一行下面最多写几条问题：再多的写满了整页，整份的去看「诊断信息」
PACK_NOTE_LINES = 3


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


def _confirm(parent: QWidget, title_key: str, text_key: str, confirm_key: str, **kw) -> bool:
    """两颗按钮的确认框：一颗「取消」，一颗是那件要确认的事。回车和 Esc 都算取消。

    按钮的文字走 i18n 而不用 Qt 自带的 Yes/No：那两颗不会跟着界面语言换。
    ``kw`` 填词条里的占位（比如要覆盖的文件名）。
    """
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(i18n.tr(title_key))
    box.setTextFormat(Qt.TextFormat.PlainText)  # 里面会拼进文件名，不当富文本画
    box.setText(i18n.tr(text_key, **kw))
    cancel = box.addButton(i18n.tr("cancel"), QMessageBox.ButtonRole.RejectRole)
    confirm = box.addButton(i18n.tr(confirm_key), QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is confirm


def _notice(parent: QWidget, title: str, text: str, *, warning: bool = False) -> None:
    """只有一颗「知道了」的提示框，用来说一件得让人看一眼的事（导入的结果这些）。

    文字是调用方拼好的整句，里面会有文件名、配置里不认识的键这些不是程序自己写的话，
    所以一律当纯文字显示，不让它们被当成富文本画出来。
    """
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Information)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    button = box.addButton(i18n.tr("dismiss"), QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(button)
    box.exec()


def _ask_key(parent: QWidget) -> Optional[bool]:
    """导出配置前问一句 Key 怎么写：``False`` 打码（默认），``True`` 带明文，``None`` 不导出了。

    带明文是会漏 Key 的那一步，不做成默认：回车落在打码的那颗上，Esc 是取消。
    """
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(i18n.tr("export_key_title"))
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(i18n.tr("export_key_text"))
    plain = box.addButton(i18n.tr("export_with_key"), QMessageBox.ButtonRole.ActionRole)
    masked = box.addButton(i18n.tr("export_masked"), QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(i18n.tr("cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(masked)
    box.setEscapeButton(cancel)
    box.exec()
    clicked = box.clickedButton()
    if clicked is plain:
        return True
    if clicked is masked:
        return False
    return None


class _SearchBox(QLineEdit):
    """侧栏顶上的搜索框。里面打着字的时候按 Esc 只清空搜索、各页恢复，不关设置窗口；
    框是空的，Esc 照旧关窗口。"""

    def keyPressEvent(self, event) -> None:  # noqa: ANN001 - Qt 的约定
        if event.key() == Qt.Key.Key_Escape and self.text():
            self.clear()
            return
        super().keyPressEvent(event)


def _compact_json(value: Mapping) -> str:
    """一个 JSON 对象在单行文本框里的样子：不留多余空白、中文照写。空对象就是空框。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")) if value else ""


def _plain(text: str) -> str:
    """标签上的字去掉标记、并掉多余的空白：富文本标签里那段 <a href=…> 不是给人搜的。"""
    return " ".join(re.sub(r"<[^>]*>", "", str(text or "")).split())


def _shown_texts(unit: QWidget, secret: Optional[QWidget] = None) -> List[str]:
    """此刻写在一行里的字：标签、按钮、下拉的各项、输入框的提示和内容。
    ``secret`` 那个框里的内容不收（API Key 是什么，不进任何别的地方）。"""
    texts = []
    for widget in (unit, *unit.findChildren(QWidget)):
        if widget is secret:
            continue
        if isinstance(widget, QLabel):
            texts.append(_plain(widget.text()))
        elif isinstance(widget, QComboBox):
            texts += [_plain(widget.itemText(i)) for i in range(widget.count())]
        elif isinstance(widget, QLineEdit):
            texts += [widget.text(), widget.placeholderText()]
        elif isinstance(widget, QAbstractButton):
            texts.append(widget.text())
    return [text for text in texts if text]


def _is_row_unit(widget: QWidget) -> bool:
    """这个控件是不是一行可以搬走的设置：它自己、或者它里面的行，带着 settingRow 记号。"""
    if widget.property("settingRow") is True:
        return True
    return any(child.property("settingRow") is True for child in widget.findChildren(QWidget))


def _group_header(text: str) -> QWidget:
    """搜索结果里「这几行来自哪一页」的小标题：和页内的小节标题同一种摆法。"""
    head = QWidget()
    box = QVBoxLayout(head)
    box.setContentsMargins(0, 14, 0, 4)
    label = QLabel(text)
    label.setObjectName("sect")
    label.setTextFormat(Qt.TextFormat.PlainText)
    box.addWidget(label)
    return head


class _PingWorker(QThread):
    """「测试连接」：在一条线程上真的向模型发一句很短的话（会联网），回来是一句结果。

    只在用户点了那个按钮时才起一条；结果通过 ``done`` 送回主线程。
    """

    done = Signal(str, bool)  # 一句结果, 是否成功

    def __init__(self, ai, parent=None) -> None:
        super().__init__(parent)
        self.ai = ai

    def run(self) -> None:
        try:
            self.done.emit(test_connection(self.ai), True)
        except AIError as e:
            self.done.emit(e.message, False)
        except Exception as e:  # noqa: BLE001 - 任何失败都变成一句看得懂的提示
            self.done.emit(i18n.tr("ping_error", detail=str(e))[:60], False)


def _page_height(page: Optional[QWidget]) -> int:
    """一页内容需要多高：按内容区真实的宽度折过行之后的高（窗口宽度是定死的，
    内容区也就定宽）。页里没有会折行的东西时问不出「这个宽度要多高」，退回 sizeHint。"""
    if page is None:
        return 0
    height = page.heightForWidth(PAGE_WIDTH - SIDEBAR_WIDTH)
    return height if height >= 0 else page.sizeHint().height()


def _leaning(axis: str, positive: bool) -> str:
    """小条下面那句「偏黏人」里的那个词，跟着界面语言走；英文的两头是大写开头的词，
    接在句子中间就改成小写。"""
    word = describe(axis, positive, i18n.language())
    return word.lower() if i18n.language().startswith("en") else word


class _PageScroll(QScrollArea):
    """一页内容的滚动框。页面需要多高就给多高；窗口被屏幕高度限住时，多出来的在框里滚，
    绝不把行压矮——说明小字一压就会被裁掉半行。"""

    def __init__(self, page: QWidget, on_resized: Callable[[], None]) -> None:
        super().__init__()
        self.page = page
        self._on_resized = on_resized
        self._unsticking = False
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(page)
        page.installEventFilter(self)
        self.keep_full_height()

    def keep_full_height(self) -> None:
        """把页面的最小高度钉在它此刻需要的高度上。需要的高变了（折行换了、字号换了、
        多了一行提示）就告诉窗口去收放。"""
        height = _page_height(self.page)
        if self.page.minimumHeight() != height:
            self.page.setMinimumHeight(height)
        self._on_resized()
        self._unstick()

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt 的约定
        super().resizeEvent(event)
        self._unstick()

    def _unstick(self) -> None:
        """松开「卡住」的竖滚动条。

        滚动框刚建出来时视口很小，竖滚动条先冒了出来；它一出来视口就窄了一条，
        折行的字多占一行，Qt 再量时又觉得非滚不可——本来整页放得下的，滚动条却留着不走。
        这里按滚动框的整个宽度（窗口定宽，内容区就是 ``PAGE_WIDTH - SIDEBAR_WIDTH``）
        再量一次：放得下就让 Qt 关掉滚动条重量一遍。视口的高不随滚动条变，所以终态是稳的。
        """
        if self._unsticking or not self.verticalScrollBar().isVisible():
            return
        if _page_height(self.page) > self.viewport().height():
            return
        self._unsticking = True
        try:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        finally:
            self._unsticking = False

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:
            self.keep_full_height()  # 行里的字换了、字号换了：需要的高度跟着变
        return False


class _TraitBar(QWidget):
    """性格的一根小条：一条横线，正中一道细刻度，圆点按偏移停在相应的位置。

    只读，不拿焦点。偏移折成 -1 到 1（两端的 `personality.MAX_OFFSET` 就是 ±1），0 在正中。
    """

    TICK = "#9a9188"  # 正中的刻度：和说明小字同一个暖灰

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._value = 0.0
        self.setFixedSize(BAR_WIDTH, BAR_HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_value(self, value: float) -> None:
        self._value = max(-1.0, min(1.0, float(value)))
        self.update()

    def value(self) -> float:
        return self._value

    def dot_x(self) -> float:
        """圆点圆心的横坐标（相对这个小条的左沿）。"""
        return self.width() / 2 + self._value * (self.width() - BAR_DOT) / 2

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        mid = self.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(SWITCH_OFF))
        p.drawRoundedRect(QRectF(0.5, mid - 2, self.width() - 1, 4), 2, 2)
        p.setBrush(QColor(self.TICK))
        p.drawRect(QRectF(self.width() / 2 - 0.5, mid - 6, 1, 12))
        p.setBrush(QColor(ACCENT))
        p.setPen(QPen(QColor("#ffffff"), 1.5))
        radius = BAR_DOT / 2 - 0.75  # 连描边算进去正好 BAR_DOT 那么大，停在两端也不出条
        p.drawEllipse(QPointF(self.dot_x(), mid), radius, radius)
        p.end()


class _PasswordDialog(QDialog):
    """备份密码的小窗：设密码时输两遍对上才算，输密码时只输一遍。空密码不放行。"""

    def __init__(self, parent, *, twice: bool, title_key: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(i18n.tr(title_key))
        self.setMinimumWidth(340)
        self._twice = twice

        self._first = QLineEdit()
        self._first.setEchoMode(QLineEdit.EchoMode.Password)
        self._again = QLineEdit()
        self._again.setEchoMode(QLineEdit.EchoMode.Password)
        note = QLabel(i18n.tr("backup_pw_note"))
        set_scaled_style(note, NOTE_CSS)
        self._mismatch = QLabel(i18n.tr("backup_pw_mismatch"))
        set_scaled_style(self._mismatch, NOTE_ERROR_CSS)
        self._mismatch.hide()

        form = QFormLayout()
        form.addRow(i18n.tr("backup_pw"), self._first)
        if twice:
            form.addRow(i18n.tr("backup_pw_again"), self._again)
        body = QVBoxLayout(self)
        body.setSpacing(10)
        body.addLayout(form)
        body.addWidget(note)
        body.addWidget(self._mismatch)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        body.addWidget(buttons)
        self._first.setFocus()

    def _accept(self) -> None:
        if not self._first.text():
            self.reject()  # 什么都没输就当取消了
            return
        if self._twice and self._first.text() != self._again.text():
            self._mismatch.show()
            self._again.setFocus()
            return
        self.accept()

    def password(self) -> str:
        return self._first.text()

    @classmethod
    def ask(cls, parent, *, twice: bool) -> str:
        """开窗问一句。关掉或什么都没输就给空串（调用方当取消）。"""
        dialog = cls(
            parent,
            twice=twice,
            title_key="backup_pw_title" if twice else "import_pw_title",
        )
        return dialog.password() if dialog.exec() else ""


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
        personality: Optional[PersonalityReader] = None,
        reset_personality: Optional[PersonalityReset] = None,
        open_privacy: Optional[Callable[[], None]] = None,
        chat_history_count: Optional[ChatHistoryCount] = None,
        clear_chat_history: Optional[ChatHistoryClear] = None,
        hotkeys_supported: Optional[HotkeysSupported] = None,
        hotkey_failures: Optional[HotkeyFailures] = None,
        integrations: Optional[IntegrationSource] = None,
        preview_voice: Optional[Callable[[], None]] = None,
        backup_to: Optional[Callable[[str, str], Optional[str]]] = None,
        restore_from: Optional[Callable[[str, str], Optional[str]]] = None,
        parent=None,
    ) -> None:
        """
        ``companion`` 返回此刻的相伴情况 (阶段名, 在一起几天, 陪着几小时)，用来在
        「陪伴」页显示一行；``show_card`` 打开陪伴卡。不传就不显示这一行。

        ``memories`` 返回它记住的事 [(id, 类型, 内容), ...]，类型是 name / todo /
        preference / fact；``forget_memory(id)`` 忘掉一条，``clear_memories()`` 全部忘掉。
        三个都不传，记忆页就只剩开关和说明，不出列表。

        ``personality`` 返回此刻的性格 {轴 id: 偏移}，三根轴都有，偏移在
        -0.25 到 0.25 之间；``reset_personality()`` 调回默认，返回之前有没有偏移。
        不传，「记忆」页就不出「性格」这一节。``open_privacy`` 打开隐私中心，不传
        「常规」页就不出「隐私」那一行。``chat_history_count`` 是对话记录文件里一共
        几条，``clear_chat_history()`` 清空、返回成没成；数都没给就不出那一行。
        ``hotkeys_supported`` 说这个系统能不能登记全局快捷键，``hotkey_failures``
        给上一次登记没登记上的 {动作 id: 原因码}（come / pat / chat）。
        ``integrations`` 是集成宿主：集成页照它的名单列出每一条，写上此刻的状态；
        不传，那一页就只有一句说明。
        ``backup_to(path, password)`` 备份到文件，``restore_from(path, password)``
        从备份导入。都返回 None 表示办成了，返回字符串是失败原因（界面词条的键）。
        不传，「高级」页就不出「备份与迁移」那一节。

        这些回调窗口都会调；出错只记日志、在界面上照实说一句，不让窗口挂掉。
        """
        super().__init__(parent)
        self._home = Path(home)
        self._companion = companion
        self._show_card = show_card
        self._memories_fn = memories
        self._forget_memory = forget_memory
        self._clear_memories = clear_memories
        self._personality_fn = personality
        self._reset_personality = reset_personality
        self._open_privacy = open_privacy
        self._preview_voice = preview_voice
        self._chat_count_fn = chat_history_count
        self._clear_chat_history = clear_chat_history
        self._original = config
        self._on_save = on_save
        self._diagnose = diagnose
        self._character = character
        self._variant = variant
        self._key_edited = False
        self._ping: Optional[_PingWorker] = None
        self._update_worker: Optional[UpdateWorker] = None
        self._first_show = True
        self._hotkeys_supported = self._ask_hotkeys_supported(hotkeys_supported)
        self._hotkey_failures: Dict[str, str] = self._read_hotkey_failures(hotkey_failures)
        self._integrations = integrations
        self._backup_to = backup_to
        self._restore_from = restore_from
        self._personality: Optional[Personality] = None  # None = 读不出来
        self._chat_count: Optional[int] = None  # None = 读不出来
        # 文案登记表，每项是 (设文字的回调, 词条 key, 占位参数, 这句话属于哪个控件)。
        # 换语言时重放一遍；搜索按「属于哪个控件」把每种语言的文案归到一行上。
        self._tr: List[Tuple[Callable[[str], None], str, dict, Optional[QWidget]]] = []
        # 每一行管的配置项：(行, ((段, 键), ...))。tests/test_settings.py 拿它和配置清单对账
        self._key_rows: List[Tuple[QWidget, Tuple[SettingKey, ...]]] = []
        self._pages: List[QWidget] = []
        self._scrolls: List[_PageScroll] = []
        # 搜索搬走的行，按搬走的先后：(原来的页, 行, 在那一页布局里的下标)。放回去时倒着来
        self._moved: List[Tuple[QWidget, QWidget, int]] = []
        self._result_groups: List[QWidget] = []  # 结果页里「这几行来自哪一页」的小标题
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
        set_scaled_style(self, STYLE)

        content = QStackedWidget()
        self._content = content
        self._statusbar = self._status_bar()
        # 内容区外面再包一层：平时是各页，搜索时换成搜出来的那几行（行是从各页搬过来的）
        self._result_page, result_box = self._page()
        self._result_head = self._note("")
        result_box.addWidget(self._result_head)
        result_box.addStretch(1)
        self._shell = QStackedWidget()
        self._shell.addWidget(content)
        self._shell.addWidget(_PageScroll(self._result_page, self._fit_height))
        # 页面顺序和侧栏的 NAV_ITEMS 一一对应：内容区和侧栏用同一个下标。
        # 记忆列表一建好就会回来收窗口高度，所以 _pages 得先在（_fit_height 要读它）
        self._build_pages(config, muted)
        self._memory_page_index = _page_of("tab_memory")

        side, nav_group = self._sidebar(character, variant)
        self._side = side
        self._sidebar_texts()
        # 点了分类先让搜索让位（行放回原处），再翻到那一页
        nav_group.idClicked.connect(self._leave_search)
        nav_group.idClicked.connect(content.setCurrentIndex)
        find = QShortcut(QKeySequence.StandardKey.Find, self)
        find.activated.connect(self._focus_search)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(side)
        body.addWidget(self._shell, 1)
        root.addLayout(body, 1)
        root.addWidget(self._statusbar)
        self._content.currentChanged.connect(self._on_page_switched)

        self.setFixedWidth(PAGE_WIDTH)
        self._no_default_buttons()
        self._refresh_personality()
        self._refresh_chat_history()
        self._fit_height()

    def _build_pages(self, config: AppConfig, muted: bool) -> None:
        """按一份配置把每一页建出来，放进内容区。导入了一份配置之后也走这里原地重建。"""
        self._pages = []
        self._scrolls = []
        self._key_rows = []
        for build in (
            lambda: self._general_page(config, muted),
            lambda: self._rhythm_page(config),
            lambda: self._focus_page(config),
            lambda: self._company_page(config),
            lambda: self._memory_page(config),
            lambda: self._ai_page(config),
            lambda: self._packs_page(config),
            lambda: self._plugins_page(config),
            lambda: self._hotkeys_page(config),
            lambda: self._advanced_page(config),
        ):
            page = build()
            self._pages.append(page)
            scroll = _PageScroll(page, self._fit_height)  # 比屏幕高时在这一页里滚
            self._content.addWidget(scroll)
            self._scrolls.append(scroll)

    def _no_default_buttons(self) -> None:
        """窗口里的按钮都不当「默认按钮」。

        对话框露面时会把焦点链上第一个按钮定成默认按钮，之后在任何输入框里按回车，
        除了提交输入，还会顺手点掉那个按钮（比如打开主目录）。这里没有「确定」可按，
        回车只该做输入框自己那件事。露面之前和建好之后各收一遍：记忆行的按钮是后来才加的。"""
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            if button.isDefault():
                button.setDefault(False)

    # ------------------------------------------------------------ 窗口骨架
    @staticmethod
    def _ask_hotkeys_supported(override: Optional[HotkeysSupported]) -> bool:
        """这个系统能不能登记全局快捷键。没人替它回答就去问平台层；问不出来当不能。"""
        if override is None:
            override = platform.hotkey_supported
        try:
            return bool(override())
        except Exception:  # noqa: BLE001 - 快捷键只是锦上添花，问不出来当没有
            log.exception("问不了这个系统能不能用全局快捷键")
            return False

    @staticmethod
    def _read_hotkey_failures(source: Optional[HotkeyFailures]) -> Dict[str, str]:
        """上一次登记的结果。拿不到就当没有（空字典），窗口照常打开。"""
        if source is None:
            return {}
        try:
            failures = source() or {}
        except Exception:  # noqa: BLE001
            log.exception("读取快捷键的登记结果时出错")
            return {}
        known = {action for action, _key in HOTKEY_ACTIONS}
        return {
            str(action): str(reason) for action, reason in dict(failures).items() if action in known
        }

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
        set_scaled_style(name, "font-size: 13px; font-weight: 600;")
        who.addWidget(name)
        sub = QLabel(APP_NAME)
        sub.setObjectName("meSub")
        set_scaled_style(sub, f"color: {SECT}; font-size: 11px;")
        who.addWidget(sub)
        me.addLayout(who)
        me.addStretch(1)
        self._pet_name_label = name
        box.addLayout(me)

        # 搜索框放在分类上面：内容区顶上不再占一排，各页在 13 寸屏上才都还放得下
        self._search = _SearchBox()
        self._search.setObjectName("search")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(lambda _text: self._run_search())
        box.addWidget(self._search)

        # 滑动的选中胶囊：和 PRINCIPLES 里「标签的选中胶囊在页签之间滑动」同一种过渡
        self._pill = QFrame(side, objectName="pill")
        self._pill.hide()
        self._nav_buttons: List[QToolButton] = []

        group = QButtonGroup(self)
        group.setExclusive(True)
        for i, (_key, emoji) in enumerate(NAV_ITEMS):
            btn = QToolButton(objectName="nav")
            btn.setIcon(icons.emoji_icon(emoji))
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            group.addButton(btn, i)
            box.addWidget(btn)
            self._nav_buttons.append(btn)
        box.addStretch(1)
        group.idClicked.connect(lambda _id: self._slide_pill(animate=True))
        return side, group

    def _sidebar_texts(self) -> None:
        """侧栏上会随界面语言换的字：窗口标题、搜索框的提示、每个分类的名字。

        页面重建（导入了配置）之后登记表是空的，这里要把它们重新登记一遍。"""
        self._put(self.setWindowTitle, "window_title", app=APP_NAME)
        self._put(self._search.setPlaceholderText, "search_placeholder")
        self._put(self._search.setAccessibleName, "search_placeholder")
        for btn, (key, _emoji) in zip(self._nav_buttons, NAV_ITEMS):
            self._put(btn.setText, key)

    def _focus_search(self) -> None:
        """Ctrl+F / Cmd+F：直接跳到搜索框里打字。"""
        self._search.setFocus()
        self._search.selectAll()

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
        set_scaled_style(self._status, STATUS_CSS)
        row.addWidget(self._status)
        row.addStretch(1)
        self._settle_status()
        self._statusbar = bar
        return bar

    def _settle_status(self, fade: bool = False) -> None:
        self._status.setText(i18n.tr("status_instant"))
        set_scaled_style(self._status, STATUS_CSS)
        if fade:  # 「已保存」闪完回到默认，也走一遍 150ms 淡入，不瞬跳
            self._fade_in_status()

    def _flash_saved(self, message: Optional[str] = None) -> None:
        """状态条上闪一下。默认是「已保存」；删记忆这类不落盘的事，换一句自己的话。"""
        self._status.setText(message or i18n.tr("status_saved"))
        set_scaled_style(self._status, STATUS_OK_CSS)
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
        set_scaled_style(self._status, STATUS_ERROR_CSS)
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

    def _row(
        self,
        label_key: str,
        ctl: QWidget,
        *,
        hint_key: Optional[str] = None,
        keys: Sequence[SettingKey] = (),
    ) -> QFrame:
        """一行：左标签（可带说明小字），右控件。控件右缘对齐到同一条线。

        ``keys`` 是这一行管的配置项 ``(段, 键)``，照 config.json 里的写法。登记下来有两个
        用处：tests/test_settings.py 拿它和配置清单对账（一项配置不能只有手改 JSON 这一条路）；
        搜索时照着键名（timeout_sec）也找得到这一行。
        """
        frame, row = self._bare_row()
        frame.setProperty("settingRow", True)  # 搜索认这个：这一整行可以搬走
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
        if keys:
            self._key_rows.append((frame, tuple(keys)))
        return frame

    def _row_block(
        self,
        label_key: str,
        ctl: QWidget,
        hint_key: str,
        *,
        keys: Sequence[SettingKey] = (),
    ) -> QWidget:
        """一行 + 行下方全宽的说明小字。说明长的时候用这种，不跟控件列抢宽度。

        返回的是包着它们的那一块：搜索时整块搬走，说明跟着行走。"""
        cell = QWidget()
        box = QVBoxLayout(cell)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        box.addWidget(self._row(label_key, ctl, keys=keys))
        hint = self._note("")
        box.addWidget(hint)
        self._put(hint.setText, hint_key)
        return cell

    def _set_rows_enabled(self, rows: Sequence[QWidget], on: bool) -> None:
        """总开关管着的那几行：关了就整行淡下去（标签一起），开了恢复。"""
        for row in rows:
            row.setEnabled(on)

    def _note(self, text: str) -> QLabel:
        """一句说明小字：暖灰、12px、会自动换行。一律当纯文字：里面会拼进主目录的路径、
        包的名字、文件名这些不是程序自己写的话，QLabel 默认会把它们当富文本解释。"""
        label = QLabel(text)
        label.setObjectName("hint")
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        return label

    def _put(
        self, setter: Callable[[str], None], key: str, *, owner: Optional[QWidget] = None, **kw
    ) -> None:
        """登记一句会随界面语言变化的文案，现在就设上。

        顺带记下这句话长在哪个控件上（绑定的方法才看得出是谁的，匿名函数看不出，所以
        匿名的自己用 ``owner`` 说明）：搜索要按「一行」把每种语言的文案归拢。"""
        setter(i18n.tr(key, **kw))
        if owner is None:
            bound = getattr(setter, "__self__", None)
            owner = bound if isinstance(bound, QWidget) else None
        self._tr.append((setter, key, kw, owner))

    def _retranslate(self) -> None:
        """界面语言变了：把登记过的文案全部重放一遍。"""
        for setter, key, kw, _owner in self._tr:
            setter(i18n.tr(key, **kw))
        self._pet_name_label.setText(self._pet_name())
        self._refresh_companion()
        self._sync_memory_state()
        self._render_memories()  # 列表里的标签是建行时才取的词，重画一遍就换过来了
        self._refresh_key_hint()  # Key 行的说明看地址是不是指向本机
        self._refresh_hotkey_notes()  # 快捷键每行下面的校验结果
        self._refresh_pack_notes()  # 资源包每行下面的「哪儿错了」（英文界面下多一句说明）
        self._refresh_plugin_rows()  # 集成每块的「能碰你什么」「现在怎么样」和选项的话
        self._refresh_personality()
        self._refresh_chat_history()
        self._run_search()  # 打着字在搜：换了一种语言，对得上的行可能不一样了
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

    def _screen_cap(self) -> int:
        """窗口最多这么高：给屏幕上下留一点，别贴边。问不到屏幕就按 720 高的小笔记本算。"""
        screen = screen_of(self)
        height = screen.availableGeometry().height() if screen is not None else 0
        return max(MIN_WINDOW_HEIGHT, (height or FALLBACK_SCREEN_HEIGHT) - SCREEN_MARGIN)

    def _fit_height(self, _index: int = -1) -> None:
        """窗口高度收紧到当前页需要的位置：设置窗口不该被拉出一大片空白。

        QStackedLayout 的 sizeHint 和 QTabWidget 一样取「所有页的最大值」（为了
        让窗口不跳），直接用会让矮页下面空一大块——所以手动算：当前页的高、
        侧栏自己要的高、窗口下限，三者取 max，再加上状态条。当前页比屏幕还高时
        不再撑窗口：窗口收到屏幕以内，多出来的在页里滚（``_PageScroll``）。
        """
        index = self._content.currentIndex()
        page = self._pages[index] if 0 <= index < len(self._pages) else None
        shell = getattr(self, "_shell", None)
        if shell is not None and shell.currentIndex() == 1:
            page = self._result_page  # 正在搜索：高度跟着搜出来的那几行走
        chrome = self._statusbar.sizeHint().height()
        body = max(_page_height(page), self._sidebar_height())
        body = max(MIN_WINDOW_HEIGHT - chrome, min(body, self._screen_cap() - chrome))
        self.setFixedHeight(body + chrome)

    def _sidebar_height(self) -> int:
        """侧栏自己要多高才放得下（小像 + 搜索框 + 分类）。

        窗口矮过它，分类行就被压扁：大字号下最矮的几页正好是这样。侧栏还没建的时候
        （建页面的途中就会回来收一次高度）按 0 算，建好了再按它算。
        """
        side = getattr(self, "_side", None)
        return side.sizeHint().height() if side is not None else 0

    def showEvent(self, e) -> None:
        self._no_default_buttons()  # 要赶在对话框自己挑默认按钮之前
        super().showEvent(e)
        # 每次露面都重新取一遍：它的性格、对话记录的条数，在窗口关着的时候也会变
        self._refresh_personality()
        self._refresh_chat_history()
        self._refresh_pack_notes()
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

        # 「把它的话读出来」：气泡出现时用系统语音读一句。默认关。
        self.voice_say = _Switch(config.sound.voice)
        self.voice_say.toggled.connect(lambda _on: self._queue_save())
        voice_ctl = QWidget()
        voice_row = QHBoxLayout(voice_ctl)
        voice_row.setContentsMargins(0, 0, 0, 0)
        voice_row.setSpacing(10)
        self.voice_preview = QPushButton()
        self.voice_preview.clicked.connect(self._preview_voice_line)
        self.voice_preview.setEnabled(self._preview_voice is not None and config.sound.voice)
        self.voice_say.toggled.connect(
            lambda on: self.voice_preview.setEnabled(on and self._preview_voice is not None)
        )
        voice_row.addWidget(self.voice_preview)
        voice_row.addWidget(self.voice_say)
        self._put(self.voice_preview.setText, "voice_preview")

        self.language = QComboBox()
        for value, label in self._language_choices():
            self.language.addItem(label, value)
        index = self.language.findData(config.ui.language)
        self.language.setCurrentIndex(index if index >= 0 else 0)
        self.language.currentIndexChanged.connect(self._on_language)
        # 「自动（跟随系统）」是文案要跟着语言换；语言名本身是母语名，不换
        self._put(
            lambda text: self.language.setItemText(0, text), "language_auto", owner=self.language
        )

        # 界面字号三档：选了马上落盘。全局字号由应用层换，_apply 回头发现倍数变了，
        # 窗口自己跟着刷（_on_text_resized）
        self.text_size = QComboBox()
        sizes = [choice for choice, _key in TEXT_SIZE_CHOICES]
        for index, (_choice, label_key) in enumerate(TEXT_SIZE_CHOICES):
            self.text_size.addItem(i18n.tr(label_key), sizes[index])
            self._put(
                lambda text, i=index: self.text_size.setItemText(i, text),
                label_key,
                owner=self.text_size,
            )
        wanted = config.ui.text_size if config.ui.text_size in sizes else fonts.DEFAULT_TEXT_SIZE
        self.text_size.setCurrentIndex(sizes.index(wanted))
        self.text_size.currentIndexChanged.connect(self._on_text_size)
        self.high_contrast = _Switch(config.ui.high_contrast)
        self.high_contrast.toggled.connect(lambda _on: self._queue_save())

        page, box = self._page()
        self._sect(box, "sect_language", first=True)
        lang_ctl = QWidget()
        lang_row = QHBoxLayout(lang_ctl)
        lang_row.setContentsMargins(0, 0, 0, 0)
        lang_row.addWidget(self.language)
        self._rows(
            box,
            self._row("language", lang_ctl, keys=(("ui", "language"),)),
            self._row("set_text_size", self.text_size, keys=(("ui", "text_size"),)),
            self._row(
                "set_high_contrast",
                self.high_contrast,
                hint_key="set_high_contrast_hint",
                keys=(("ui", "high_contrast"),),
            ),
            self._row_block("sound", sound_ctl, "volume_hint", keys=(("sound", "volume"),)),
            # 「把它的话读出来」：704 屏上常规页放不下带说明的一行，说明写在
            # docs/CONFIGURATION.md 的声音一节里
            self._row("voice_say", voice_ctl, keys=(("sound", "voice"),)),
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
        if self._open_privacy is not None:
            # 隐私中心：它知道我什么、想删就删。没人给打开的办法就不出这一行
            privacy_ctl = QWidget()
            privacy_row = QHBoxLayout(privacy_ctl)
            privacy_row.setContentsMargins(0, 0, 0, 0)
            self.privacy_btn = QPushButton()
            self.privacy_btn.clicked.connect(self._open_privacy_center)
            self._put(self.privacy_btn.setText, "set_privacy_open")
            privacy_row.addWidget(self.privacy_btn)
            self._rows(box, self._row("set_privacy", privacy_ctl, hint_key="set_privacy_hint"))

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
            self._row(
                "update_auto",
                self.update_auto,
                hint_key="update_auto_hint",
                keys=(("update", "auto_check"),),
            ),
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

    def _preview_voice_line(self) -> None:
        """「试听一句」：交给应用层用当前角色的声音读。点的那一下是安全的。"""
        if self._preview_voice is not None:
            try:
                self._preview_voice()
            except Exception:  # noqa: BLE001 - 界面上的回调不许把窗口带倒
                log.exception("试听语音失败")

    def _show_volume(self, value: int) -> None:
        """滑块动一下：旁边的百分数立刻跟着换，落盘照旧等半秒。"""
        self.volume_label.setText(f"{value} %")
        self._queue_save()

    def _open_privacy_center(self) -> None:
        try:
            self._open_privacy()
        except Exception:  # noqa: BLE001 - 打不开只说一声，设置窗口照常
            log.exception("打开隐私中心时出错")
            self._fail_status(i18n.tr("privacy_open_failed"))

    # ------------------------------------------------------------ 快捷键页
    def _hotkeys_page(self, config: AppConfig) -> QWidget:
        """全局快捷键：叫它过来、摸一下、和它聊天。登记了的组合键别的程序就用不了了，
        所以开关默认关着。单独一页：常规页放不下这么一节，挤在底下要滚才看得见。"""
        self.hotkeys_on = _Switch(config.hotkeys.enabled)
        self.hotkeys_on.setEnabled(self._hotkeys_supported)
        self.hotkeys_on.toggled.connect(self._on_hotkeys_toggled)
        self._hotkey_edits: Dict[str, QLineEdit] = {}
        self._hotkey_notes: Dict[str, QLabel] = {}
        hotkey_rows = [
            self._hotkey_row(action, label_key, getattr(config.hotkeys, action))
            for action, label_key in HOTKEY_ACTIONS
        ]
        page, box = self._page()
        self.hotkeys_fullscreen = _Switch(config.hotkeys.ignore_fullscreen)
        self.hotkeys_fullscreen.toggled.connect(lambda _on: self._queue_save())
        self._sect(box, "sect_hotkeys", first=True)
        self._rows(
            box,
            self._row(
                "set_hotkeys",
                self.hotkeys_on,
                hint_key=self._hotkeys_hint_key(),
                keys=(("hotkeys", "enabled"),),
            ),
            self._hint_row("set_hotkeys_note"),
            *hotkey_rows,
            self._row(
                "set_hotkeys_fullscreen",
                self.hotkeys_fullscreen,
                hint_key="set_hotkeys_fullscreen_hint",
                keys=(("hotkeys", "ignore_fullscreen"),),
            ),
        )
        self._sync_hotkey_rows()
        box.addStretch(1)
        return page

    def _hotkey_row(self, action: str, label_key: str, text: str) -> QWidget:
        """一行快捷键：左边动作名，右边写组合键的输入框，框下面留一句校验结果的位置。

        回车或者点到别处才算改完（和别的文本框一样）：打字打到一半不校验、不落盘。
        动作 id 就是配置里 hotkeys 段的键。
        """
        cell = QWidget()
        box = QVBoxLayout(cell)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        edit = QLineEdit(text)
        edit.setFixedWidth(COMBO_WIDTH)
        edit.editingFinished.connect(self._on_hotkey_edited)
        edit.textEdited.connect(lambda _text, a=action: self._forget_hotkey_failure(a))
        self._put(edit.setPlaceholderText, "set_hotkey_none")
        self._put(edit.setAccessibleName, label_key)
        note = self._note("")
        note.setObjectName("hotkeyNote")
        set_scaled_style(note, NOTE_CSS)
        note.hide()
        box.addWidget(self._row(label_key, edit, keys=(("hotkeys", action),)))
        box.addWidget(note)
        self._hotkey_edits[action] = edit
        self._hotkey_notes[action] = note
        return cell

    def _hotkeys_hint_key(self) -> str:
        """开关那一行的说明：用不了的系统的直说用不了，别让人开了又没反应。"""
        return "set_hotkeys_hint" if self._hotkeys_supported else "hotkey_unsupported"

    def _on_hotkeys_toggled(self, _on: bool) -> None:
        self._sync_hotkey_rows()
        self._queue_save()

    def _sync_hotkey_rows(self) -> None:
        """开关开着、而且这个系统用得了，三行组合键才能编辑。"""
        on = self._hotkeys_supported and self.hotkeys_on.isChecked()
        for edit in self._hotkey_edits.values():
            edit.setEnabled(on)
        self._refresh_hotkey_notes()

    def _on_hotkey_edited(self) -> None:
        """一行组合键改完了：先说校验结果，再排进保存队列。"""
        self._refresh_hotkey_notes()
        self._queue_save()

    def _forget_hotkey_failure(self, action: str) -> None:
        """这一行一动字，上一次没登记上的原因就过期了——那是老组合键的事。"""
        self._hotkey_failures.pop(action, None)
        self._refresh_hotkey_notes()

    def show_hotkey_failures(self, failures: Dict[str, str]) -> None:
        """应用层登记完快捷键，把没登记上的 {动作 id: 原因码} 给过来：在对应那一行下面
        照实说一句原因。空字典就是全登记上了，把之前说过的话收回去。"""
        self._hotkey_failures = self._read_hotkey_failures(lambda: failures)
        self._refresh_hotkey_notes()

    @staticmethod
    def _hotkey_failure_key(reason: str) -> str:
        """原因码 → 词条：hotkey_bad、hotkey_duplicate、hotkey_conflict……不认识的码按出错说。"""
        return "hotkey_" + reason if reason in hotkeys.REASONS else "hotkey_error"

    @staticmethod
    def _taken_combos() -> Set[Tuple[int, int]]:
        """这个系统上常被系统或别的程序占着的组合键。写法千差万别，比之前都翻成键码。"""
        combos = {
            hotkeys.parse_combo(name) for name in TAKEN_SHORTCUTS.get(platform.platform_name(), ())
        }
        combos.discard(None)
        return combos

    def _refresh_hotkey_notes(self) -> None:
        """三行组合键下面各有一句校验结果，没问题就不占地方。

        先说最要紧的：写法认不出来，再是和别的动作重复，再是上一次没登记上（平台层给的
        原因）。都没事、只是系统或别的程序常占着这个组合键的，不拦着，提醒一句。
        开关关着（或者这个系统用不了）就都不说。
        """
        active = self._hotkeys_supported and self.hotkeys_on.isChecked()
        combos = {a: hotkeys.parse_combo(e.text().strip()) for a, e in self._hotkey_edits.items()}
        counts: Dict[Tuple[int, int], int] = {}
        for combo in combos.values():
            if combo is not None:
                counts[combo] = counts.get(combo, 0) + 1
        taken = self._taken_combos() if active else set()
        changed = False
        for action, edit in self._hotkey_edits.items():
            combo, text = combos[action], edit.text().strip()
            key, error = "", False
            if active and text:
                if combo is None:
                    key, error = "hotkey_bad", True
                elif counts[combo] > 1:
                    key, error = "hotkey_duplicate", True
                elif action in self._hotkey_failures:
                    key, error = self._hotkey_failure_key(self._hotkey_failures[action]), True
                elif combo in taken:
                    key = "set_hotkey_taken"
            note = self._hotkey_notes[action]
            changed = changed or bool(key) == note.isHidden()
            if key:
                note.setText(i18n.tr(key))
                set_scaled_style(note, NOTE_ERROR_CSS if error else NOTE_CSS)
                note.show()
            else:
                note.hide()
        if changed:
            self._fit_height()

    def _hotkey_value(self, action: str) -> str:
        """这个动作要写进配置的组合键。空框就是不设；认不出的写法不写进去，
        配置里原样留着原来的那个（界面上那一行照实说没存上）。"""
        text = self._hotkey_edits[action].text().strip()
        if not text:
            return ""
        if hotkeys.parse_combo(text) is not None:
            return text
        return getattr(self._original.hotkeys, action)

    # ------------------------------------------------------------ 资源包页
    def _packs_page(self, config: AppConfig) -> QWidget:
        """主目录 packs/ 下的资源包逐个开关。包名和说明是包内数据，不走 i18n。

        资源包是内容不是配置，单独一页。哪个包出了问题，在它那一行下面照实写
        （``_refresh_pack_notes``）；不会有人为了写一个包去翻日志。
        """
        from deskling import packs

        self._pack_switches: dict = {}
        self._pack_notes: Dict[str, QLabel] = {}  # 包 id -> 名字下面那句「哪儿错了」
        self._pack_infos: Dict[str, object] = {}  # 包 id -> 扫描出来的信息（带着它自己的问题）
        page, box = self._page()
        self._sect(box, "sect_packs", first=True)
        infos = sorted(packs.scan(self._home), key=lambda p: p.id)
        enabled = set(config.packs.enabled)
        rows = []
        for info in infos:
            sw = _Switch(info.id in enabled)
            sw.toggled.connect(lambda _on: self._queue_save())
            sw.toggled.connect(lambda _on: self._refresh_pack_notes())
            self._pack_switches[info.id] = sw
            self._pack_infos[info.id] = info
            rows.append(self._pack_row(info, sw))
        if not infos:
            rows.append(self._hint_row("packs_empty"))
        # 配置里开着、包目录里却没有的（挪走了、改名了）：说一声。存一次设置它们就从清单里掉出去了
        gone = sorted(enabled - {info.id for info in infos})
        if gone:
            rows.append(self._hint_row("packs_missing", ids=", ".join(gone)))
        self._refresh_pack_notes()
        open_dir = QPushButton()
        open_dir.clicked.connect(self._open_packs_dir)
        self._put(open_dir.setText, "packs_open_dir")
        # 「包目录」这一行也算管着 packs.enabled：一个包都没装的时候，启用清单就只在
        # 这一页管（把包放进来，它自己那一行才有开关）
        self._rows(
            box, *rows, self._row("packs", open_dir, hint_key="packs_hint", keys=PACK_ENABLED)
        )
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
        frame.setProperty("settingRow", True)  # 搜索认这个：这一行可以搬到结果里
        row = QHBoxLayout(frame)
        row.setContentsMargins(0, 7, 0, 7)
        row.setSpacing(16)
        cell = QVBoxLayout()
        cell.setSpacing(1)
        # 包里的话、文件名里的字都当纯文字显示：QLabel 默认会认富文本，包里写一段标签
        # 就能让设置窗口按它说的去画
        title = QLabel(f"{info.emoji} {info.display(i18n.language()) or info.id}")
        title.setTextFormat(Qt.TextFormat.PlainText)
        cell.addWidget(title)
        if info.description:
            hint = QLabel(info.description)
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            hint.setTextFormat(Qt.TextFormat.PlainText)
            cell.addWidget(hint)
        note = self._note("")
        set_scaled_style(note, NOTE_ERROR_CSS)
        note.hide()  # 这个包没问题就不占地方
        cell.addWidget(note)
        self._pack_notes[info.id] = note
        row.addLayout(cell, 1)
        row.addWidget(ctl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._key_rows.append((frame, PACK_ENABLED))
        return frame

    def show_pack_issues(self) -> None:
        """应用层重装完资源包以后叫一声：把每个包这次装出来的问题写回它那一行下面。"""
        self._refresh_pack_notes()

    def _refresh_pack_notes(self) -> None:
        """资源包列表里有问题的包，名字下面用红字照实说哪儿错了。

        两种问题。包本身就读不出来的（pack.json 写坏了……）不看开关：这种包开关打开了
        也没用，得让人知道为什么。开关开着才有的，是装进去的时候出的（角色没装上、
        哪一项写错了）：应用层刚装完，把问题交给这里（``show_pack_issues``）。
        一个包一次最多说三条，再多的去「诊断信息」里看整份的。
        """
        from deskling import packs

        loaded = packs.last_issues()
        changed = False
        for pid, note in self._pack_notes.items():
            lines = list(self._pack_infos[pid].issues)
            if self._pack_switches[pid].isChecked():
                lines.extend(loaded.get(pid, ()))
            was = (not note.isHidden(), note.text())
            now = (bool(lines), self._pack_note_text(lines) if lines else "")
            if now != was:
                note.setText(now[1])
                note.setVisible(now[0])
                changed = True
        if changed:
            self._fit_height()  # 行数变了，窗口高度跟着收一次

    @staticmethod
    def _pack_note_text(lines: Sequence[str]) -> str:
        """红字的内容：每条一行，最多三行，后面还有就指去「诊断信息」。

        问题本身的话只有中文。界面是英文的时候先说明一句，别让人对着中文红字发懵。
        """
        lead = i18n.tr("packs_issues_lead") if i18n.language() != "zh" else ""
        shown = [f"⚠ {line}" for line in lines[:PACK_NOTE_LINES]]
        if len(lines) > PACK_NOTE_LINES:
            shown.append("⚠ " + i18n.tr("packs_more_issues", n=len(lines) - PACK_NOTE_LINES))
        return "\n".join(([lead] if lead else []) + shown)

    def packs_enabled(self) -> tuple:
        """按界面开关的当前状态拼 enabled 清单（按包 id 排序，保持稳定）。"""
        return tuple(
            pid for pid in sorted(self._pack_switches) if self._pack_switches[pid].isChecked()
        )

    def _hint_row(self, key: str, *, keys: Sequence[SettingKey] = (), **kw) -> QFrame:
        """一整行说明小字，跟在几行设置后面当脚注。``kw`` 是词条里的占位。

        ``keys``：这一页一条可拨的都没有的时候，配置项就由这行说明代管（登记下来，
        对账和搜索才找得到它）。"""
        frame, row = self._bare_row()
        if keys:
            frame.setProperty("settingRow", True)  # 搜索认这个：这一整行可以搬走
        hint = self._note("")
        row.addWidget(hint, 1)
        self._put(hint.setText, key, **kw)
        if keys:
            self._key_rows.append((frame, tuple(keys)))
        return frame

    # ------------------------------------------------------------ 集成页
    def _plugins_page(self, config: AppConfig) -> QWidget:
        """随程序带来的每条集成一块：开关、它能碰你什么、现在怎么样，下面是它问你什么。

        开关管的、你答的，都照别的设置一样落进 config.json（plugins.enabled、
        plugins.settings），由应用层交给宿主。名单和此刻的状态问宿主要；宿主没给
        （``integrations`` 不传）就只剩一句说明——这一行说明代管着那两项配置，对账和
        搜索才找得到它们。
        """
        page, box = self._page()
        self._sect(box, "sect_plugins", first=True)
        self._plugin_switches: Dict[str, _Switch] = {}
        self._plugin_fields: Dict[Tuple[str, str], SettingField] = {}
        self._plugin_classes: Dict[str, Type[Integration]] = {}
        self._plugin_touch: Dict[str, QLabel] = {}  # 集成 id -> 「能碰你什么」
        self._plugin_state: Dict[str, QLabel] = {}  # 集成 id -> 「现在怎么样」
        self._plugin_touched: Set[str] = set()  # 你动过它问的东西的那些集成
        known = list(self._integrations.known) if self._integrations is not None else []
        rows: List[QWidget] = [
            self._hint_row("plugins_what", keys=PLUGIN_ENABLED + PLUGIN_SETTINGS)
        ]
        for cls in known:
            rows.append(self._plugin_block(cls, config))
        if not known:
            rows.append(self._hint_row("plugins_empty"))
        self._rows(box, *rows)
        self._refresh_plugin_rows()
        box.addStretch(1)
        return page

    def _plugin_block(self, cls: Type[Integration], config: AppConfig) -> QWidget:
        """一条集成的一块：标题行（名字、一句话、能碰你什么、现在怎么样，右边是开关），
        下面缩进着它问你的那几样，一样一行。"""
        cell = QWidget()
        column = QVBoxLayout(cell)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        frame, row = self._bare_row()
        frame.setProperty("settingRow", True)  # 搜索认这个：这一块可以搬到结果里
        row.setSpacing(16)
        head = QVBoxLayout()
        head.setSpacing(1)
        title = QLabel()
        head.addWidget(title)
        self._put(title.setText, "plug_name_" + cls.id)
        what = self._note("")
        head.addWidget(what)
        self._put(what.setText, "plug_what_" + cls.id)
        touch = self._note("")
        head.addWidget(touch)
        state = self._note("")
        state.hide()  # 关着的时候没什么可说的
        head.addWidget(state)
        row.addLayout(head, 1)
        switch = _Switch(cls.id in config.plugins.enabled)
        switch.toggled.connect(lambda _on, pid=cls.id: self._on_plugin_toggled(pid))
        row.addWidget(switch, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._key_rows.append((frame, PLUGIN_ENABLED))
        column.addWidget(frame)
        self._plugin_switches[cls.id] = switch
        self._plugin_classes[cls.id] = cls
        self._plugin_touch[cls.id] = touch
        self._plugin_state[cls.id] = state
        values = cls.current_values(config.plugins.values_for(cls.id))
        for setting in cls.settings:
            field = SettingField(setting, cls.id, values[setting.key], self)
            field.edited.connect(lambda pid=cls.id: self._on_plugin_edited(pid))
            name = f"plug_set_{cls.id}_{setting.key}"
            asked = self._row_block(name, field, name + "_why", keys=PLUGIN_SETTINGS)
            asked.setContentsMargins(20, 0, 0, 0)  # 缩进：这几行是问你的，归上面那条管
            column.addWidget(asked)
            self._plugin_fields[(cls.id, setting.key)] = field
        column.addSpacing(12)
        return cell

    def _on_plugin_edited(self, plugin_id: str) -> None:
        self._plugin_touched.add(plugin_id)
        self._queue_save()

    def _on_plugin_toggled(self, plugin_id: str) -> None:
        self._queue_save()
        # 关掉就不说它怎么样了；打开的要等宿主把它起起来，存完设置再看一眼
        self._refresh_plugin_rows()

    def plugins_enabled(self) -> tuple:
        """按界面开关的当前状态拼集成的启用清单（按 id 排序，保持稳定）。"""
        return tuple(
            pid for pid in sorted(self._plugin_switches) if self._plugin_switches[pid].isChecked()
        )

    def plugin_settings(self) -> dict:
        """你告诉各条集成的那几样：以打开窗口那一刻的为底，你动过的那几条按界面上的来
        （按那条集成的声明洗过），没动过的原样留着。"""
        out = {pid: dict(values) for pid, values in self._original.plugins.settings.items()}
        for plugin_id in sorted(self._plugin_touched):
            cls = self._plugin_classes.get(plugin_id)
            if cls is None:
                continue
            answered = {
                setting.key: self._plugin_fields[(plugin_id, setting.key)].value()
                for setting in cls.settings
            }
            out[plugin_id] = cls.current_values(answered)
        return out

    def refresh_integrations(self) -> None:
        """应用层叫一声：把每条集成「现在怎么样」换成宿主此刻说的。"""
        self._refresh_plugin_rows()

    def _refresh_plugin_rows(self) -> None:
        """每条集成的「它能碰你什么」「现在怎么样」，和挑一个的那种设置里选项的话：
        这些字不登记在 _put 里（前两个问宿主，后一个是按选项拼的词条），换语言要自己刷。"""
        for plugin_id, touch in self._plugin_touch.items():
            cls = self._plugin_classes[plugin_id]
            touch.setText(permissions_line(cls))
            state = self._plugin_state[plugin_id]
            text, failed = (
                state_line(self._integrations, plugin_id) if self._integrations else ("", False)
            )
            set_scaled_style(state, NOTE_ERROR_CSS if failed else NOTE_CSS)
            state.setText(text)
            # 开关关着的不写：刚关掉的那一会儿宿主还没收工，它说的还是刚才的事
            state.setVisible(self._plugin_switches[plugin_id].isChecked() and bool(text))
        for field in self._plugin_fields.values():
            field.retranslate()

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
            self._row("nap_duration", pair, keys=(("sleep", "auto_min"), ("sleep", "auto_max"))),
            self._row(
                "idle_sleep",
                self.idle_sleep,
                hint_key="idle_sleep_hint",
                keys=(("sleep", "idle_sleep_sec"),),
            ),
        )
        self._sect(box, "sect_murmurs")
        self._rows(
            box,
            self._row("nap_chance", self.nap_chance, keys=(("behavior", "nap_chance"),)),
            self._row(
                "call_interval",
                self.call_interval,
                hint_key="call_interval_hint",
                keys=(("behavior", "random_call_interval"),),
            ),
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
        self._rows(
            box,
            self._row(
                "bedtime",
                self.bedtime,
                hint_key="bedtime_hint",
                keys=(("behavior", "bedtime_enabled"),),
            ),
        )
        self._bedtime_rows = (
            self._row("bedtime_weekday", self.bedtime_weekday, keys=(BEDTIME_WEEKDAY,)),
            self._row("bedtime_weekend", self.bedtime_weekend, keys=(BEDTIME_WEEKEND,)),
        )
        self._rows(box, *self._bedtime_rows, self._hint_row("bedtime_note"))
        self._set_rows_enabled(self._bedtime_rows, self.bedtime.isChecked())
        box.addStretch(1)
        return page

    def _on_bedtime_toggled(self, on: bool) -> None:
        self._set_rows_enabled(self._bedtime_rows, on)
        self._queue_save()

    # ------------------------------------------------------------ 专注页
    def _focus_page(self, config: AppConfig) -> QWidget:
        """你干活的时候它怎么让开：免打扰时段、专注模式、番茄钟，还有你回来时它来迎接。
        这一页说明的是「别打扰」，和「陪伴」分开：两页才都放得进小笔记本的屏幕。"""
        behavior = config.behavior
        page, box = self._page()

        # 免打扰时段：开关关着时两个键存空串。时间框里始终有一个时刻，
        # 所以刚打开时如果原来没存过，落盘的就是 22:00 ~ 08:00
        quiet_on = bool(behavior.quiet_hours_start and behavior.quiet_hours_end)
        self.quiet = _Switch(quiet_on)
        self.quiet.toggled.connect(self._on_quiet_toggled)
        self.quiet_start = self._time_edit(behavior.quiet_hours_start, QUIET_DEFAULT[0])
        self.quiet_end = self._time_edit(behavior.quiet_hours_end, QUIET_DEFAULT[1])
        self._sect(box, "sect_quiet", first=True)
        self._rows(
            box,
            self._row(
                "set_quiet",
                self.quiet,
                hint_key="set_quiet_hint",
                keys=(QUIET_START, QUIET_END),
            ),
        )
        self._quiet_rows = (
            self._row("set_quiet_start", self.quiet_start, keys=(QUIET_START,)),
            self._row("set_quiet_end", self.quiet_end, keys=(QUIET_END,)),
        )
        self._rows(box, *self._quiet_rows, self._hint_row("set_quiet_note"))
        self._set_rows_enabled(self._quiet_rows, quiet_on)

        # 专注与陪伴
        self.focus_mode = _Switch(behavior.focus_mode)
        self.focus_mode.toggled.connect(lambda _on: self._queue_save())
        self.flag_guard = _Switch(behavior.flag_guard)
        self.flag_guard.toggled.connect(lambda _on: self._queue_save())
        self.return_ritual = _Switch(behavior.return_ritual)
        self.return_ritual.toggled.connect(lambda _on: self._queue_save())
        self.pomodoro_work = self._spin(5, 120, config.pomodoro.work_min, "unit_min")
        self.pomodoro_break = self._spin(1, 60, config.pomodoro.break_min, "unit_min")
        for spin in (self.pomodoro_work, self.pomodoro_break):
            spin.valueChanged.connect(lambda _v: self._queue_save())
        self._sect(box, "sect_focus")
        self._rows(
            box,
            self._row(
                "set_focus",
                self.focus_mode,
                hint_key="set_focus_hint",
                keys=(("behavior", "focus_mode"),),
            ),
            self._row(
                "set_flag_guard",
                self.flag_guard,
                hint_key="set_flag_guard_hint",
                keys=(("behavior", "flag_guard"),),
            ),
            self._row(
                "set_return_ritual", self.return_ritual, keys=(("behavior", "return_ritual"),)
            ),
            self._row("set_pomodoro_work", self.pomodoro_work, keys=(("pomodoro", "work_min"),)),
            self._row("set_pomodoro_break", self.pomodoro_break, keys=(("pomodoro", "break_min"),)),
            self._hint_row("set_pomodoro_hint"),
        )
        box.addStretch(1)
        return page

    # ------------------------------------------------------------ 陪伴页
    def _company_page(self, config: AppConfig) -> QWidget:
        """它怎么陪你：话说多满、过节的样子。"""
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
            self._row(
                "set_hourly_budget",
                self.hourly_budget,
                hint_key="set_hourly_budget_hint",
                keys=(("behavior", "hourly_line_budget"),),
            ),
            self._row(
                "set_line_dedup", self.line_dedup, keys=(("behavior", "line_dedup_enabled"),)
            ),
        )

        # 陪伴与节日：节日彩蛋一个开关全关；相伴情况只是一行小字，不做进度条
        self.festivals = _Switch(config.behavior.festivals_enabled)
        self.festivals.toggled.connect(lambda _on: self._queue_save())
        self.achievements = _Switch(config.behavior.achievements_enabled)
        self.achievements.toggled.connect(lambda _on: self._queue_save())
        self.weekly_report = _Switch(behavior.weekly_report)
        self.weekly_report.toggled.connect(lambda _on: self._queue_save())
        companion_ctl = self._companion_ctl()
        self._sect(box, "sect_companion")
        self._rows(
            box,
            self._row(
                "settings_festivals",
                self.festivals,
                hint_key="settings_festivals_desc",
                keys=(("behavior", "festivals_enabled"),),
            ),
            self._row(
                "settings_achievements",
                self.achievements,
                hint_key="settings_achievements_desc",
                keys=(("behavior", "achievements_enabled"),),
            ),
            self._row_block(
                "set_weekly_report",
                self.weekly_report,
                "set_weekly_report_hint",
                keys=(("behavior", "weekly_report"),),
            ),
        )
        if companion_ctl is not None:
            self._rows(box, self._row("companion", companion_ctl))

        # 健康提醒：久坐、喝水、护眼，全部默认关。到点它做个小动作、说一句话，
        # 不用系统通知；每种一小时至多一次，专注和免打扰里不说（behavior 层管）
        health = config.health
        self.health_sitting = _Switch(health.sitting)
        self.health_water = _Switch(health.water)
        self.health_eyes = _Switch(health.eyes)
        for switch in (self.health_sitting, self.health_water, self.health_eyes):
            switch.toggled.connect(lambda _on: self._queue_save())
        self._sect(box, "sect_health")
        self._rows(
            box,
            self._row(
                "health_sitting",
                self.health_sitting,
                hint_key="health_sitting_hint",
                keys=(("health", "sitting"),),
            ),
            self._row(
                "health_water",
                self.health_water,
                hint_key="health_water_hint",
                keys=(("health", "water"),),
            ),
            self._row(
                "health_eyes",
                self.health_eyes,
                hint_key="health_eyes_hint",
                keys=(("health", "eyes"),),
            ),
            self._hint_row("health_note"),
        )
        box.addStretch(1)
        return page

    # ------------------------------------------------------------ 性格
    def _personality_body(self) -> QWidget:
        """三根只读的小条，一根轴一行：两头是这根轴的两个名字，圆点按偏移停在相应的位置，
        条下面一句它偏没偏。最后一行是小节的说明和「调回默认」。"""
        cell = QWidget()
        box = QVBoxLayout(cell)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self._trait_bars: Dict[str, _TraitBar] = {}
        self._trait_notes: Dict[str, QLabel] = {}
        self._trait_names: List[Tuple[QLabel, str, bool]] = []
        grid = QGridLayout()
        grid.setContentsMargins(0, 7, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0, 1)  # 两头的名字各占一半：小条落在这一行正中
        grid.setColumnStretch(2, 1)
        for row, axis in enumerate(AXES):
            left, right = QLabel(), QLabel()
            bar = _TraitBar()
            note = self._note("")
            set_scaled_style(note, NOTE_CSS)
            self._trait_bars[axis] = bar
            self._trait_notes[axis] = note
            self._trait_names += [(left, axis, True), (right, axis, False)]
            grid.addWidget(
                left, row * 2, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            grid.addWidget(bar, row * 2, 1)
            grid.addWidget(
                right, row * 2, 2, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            grid.addWidget(note, row * 2 + 1, 0, 1, 3, Qt.AlignmentFlag.AlignHCenter)
        box.addLayout(grid)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 7, 0, 7)
        foot.setSpacing(16)
        self._personality_hint = self._note("")
        self._put(self._personality_hint.setText, "set_personality_hint")
        foot.addWidget(self._personality_hint, 1)
        self._personality_reset = QPushButton()
        self._personality_reset.clicked.connect(self._on_reset_personality)
        self._put(self._personality_reset.setText, "set_personality_reset")
        foot.addWidget(self._personality_reset, 0, Qt.AlignmentFlag.AlignVCenter)
        box.addLayout(foot)
        cell.setProperty("settingRow", True)  # 搜索认这个：性格这一整块可以搬到结果里
        self._personality_section = cell
        return cell

    def _refresh_personality(self) -> None:
        """重新问一遍它现在是什么脾气（露出窗口、换语言、调回默认之后都重新取）。
        读不出来就照实说一句，三根小条先收起来；不让窗口出错。"""
        if self._personality_fn is None:
            return
        try:
            data = self._personality_fn()
            if not isinstance(data, Mapping):
                raise TypeError("性格读出来的不是一张表")
            self._personality = Personality(data)
        except Exception:  # noqa: BLE001 - 读不出性格不该把设置窗口带崩
            log.exception("读取性格时出错")
            self._personality = None
        readable = self._personality is not None
        changed = readable and self._personality.changed
        self._personality_section.setVisible(readable)
        self._personality_unread.setVisible(not readable)
        # 没给「调回默认」的办法，按钮就灰着（不然点了没反应）
        self._personality_reset.setEnabled(changed and self._reset_personality is not None)
        self._personality_unread.setText("" if readable else i18n.tr("set_personality_unread"))
        for label, axis, positive in self._trait_names:
            label.setText(describe(axis, positive, i18n.language()))
        if readable:
            for axis in AXES:
                value, trait = self._personality.value(axis), self._personality.trait(axis)
                self._trait_bars[axis].set_value(value / MAX_OFFSET)
                note = self._trait_notes[axis]
                note.setText(
                    i18n.tr("set_personality_trait", trait=_leaning(axis, trait == axis))
                    if trait
                    else i18n.tr("set_personality_unclear")
                )
        self._fit_height()

    def _on_reset_personality(self) -> None:
        """「调回默认」：先问一句（回车和 Esc 都落在「取消」上），点了才调；调完重新取一遍，
        圆点回到正中。调不动就照实说。"""
        if self._reset_personality is None or self._personality is None:
            return
        if not _confirm(
            self,
            "set_personality_reset_title",
            "set_personality_reset_text",
            "set_personality_reset",
        ):
            return
        try:
            was_changed = bool(self._reset_personality())
        except Exception:  # noqa: BLE001 - 调不动只说一声，窗口不受影响
            log.exception("调回性格时出错")
            was_changed = None
        self._refresh_personality()
        back = self._personality is not None and not self._personality.changed
        if was_changed is None or not (was_changed or back):
            self._fail_status(i18n.tr("set_personality_reset_failed"))
        else:
            self._flash_saved(i18n.tr("set_personality_reset_done"))

    def _on_quiet_toggled(self, on: bool) -> None:
        self._set_rows_enabled(self._quiet_rows, on)
        self._queue_save()

    # ------------------------------------------------------------ 记忆页
    def _memory_page(self, config: AppConfig) -> QWidget:
        """它记住了你的什么，还有处久了长出来的那点脾气。记忆不在配置里，列表从调用方的
        回调拿；没人给就只有开关。"""
        page, box = self._page()
        self.memory = _Switch(config.behavior.memory_enabled)
        self.memory.toggled.connect(self._on_memory_toggled)

        # 说明跟在标签下面，和「登录系统时自动启动」那一行同一种摆法；
        # 开着关着说的话不一样，所以从行里把那行小字找出来留给 _sync_memory_state 换
        self._sect(box, "sect_memory", first=True)
        head = self._row(
            "set_memory",
            self.memory,
            hint_key="set_memory_hint",
            keys=(("behavior", "memory_enabled"),),
        )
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
        # 它的脾气：处久了慢慢显出来的一点偏向。没人给读的办法就不出这一节
        if self._personality_fn is not None:
            self._sect(box, "sect_personality")
            box.addWidget(self._personality_body())
            self._personality_unread = self._note("")
            self._personality_unread.setObjectName("hint")
            box.addWidget(self._personality_unread)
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
            button.setAutoDefault(
                False
            )  # 露面之后才建的按钮：不当默认按钮（见 _no_default_buttons）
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

        # 服务商：预设的几家，最后是「自定义」。选了预设就把地址和模型换成这家预设的；
        # 地址框里的字改得和哪家都对不上，下拉自己回到「自定义」
        self.provider = QComboBox()
        custom = len(providers.PROVIDERS)  # 「自定义」排在预设的后面，下标就是预设的个数
        for index, preset in enumerate(providers.PROVIDERS):
            name = "ai_provider_" + preset.id
            self.provider.addItem(i18n.tr(name), preset.id)
            self._put(
                lambda text, i=index: self.provider.setItemText(i, text), name, owner=self.provider
            )
        self.provider.addItem(i18n.tr("ai_provider_custom"), providers.CUSTOM)
        self._put(
            lambda text: self.provider.setItemText(custom, text),
            "ai_provider_custom",
            owner=self.provider,
        )
        self.provider.setFixedWidth(280)  # 和下面三个文本框右缘一条线
        index = self.provider.findData(config.ai.provider)
        self.provider.setCurrentIndex(index if index >= 0 else custom)
        self.provider.currentIndexChanged.connect(self._on_provider_chosen)

        # 地址和模型摆出存好的值，看得见才敢确认它存了；清空框就沿用配置里的值
        # （values 里回退），灰色提示词只在空框时露出来
        self.api_base = QLineEdit(config.ai.api_base)
        self.api_base.setClearButtonEnabled(True)
        self.api_base.setFixedWidth(280)
        self.api_base.editingFinished.connect(self._queue_save)
        self.api_base.textChanged.connect(self._on_api_base_changed)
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
        key_row = self._row_block(
            "api_key", self.api_key, "ai_optional_hint", keys=(("ai", "api_key"),)
        )
        self._key_hint = key_row.findChild(QLabel, "hint")  # 是不是本地的模型，说法不一样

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

        self.test_btn = QPushButton()
        self.test_btn.clicked.connect(self._test_connection)
        self._put(self.test_btn.setText, "test_connection")
        self.ping_status = QLabel("")
        self.ping_status.setWordWrap(True)
        self.ping_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        test_ctl = QWidget()
        test_row = QHBoxLayout(test_ctl)
        test_row.setContentsMargins(0, 0, 0, 0)
        test_row.setSpacing(12)
        test_row.addWidget(self.ping_status, 1)
        test_row.addWidget(self.test_btn)

        # 总开关：关了它就不联网，底下的模型、Key 这些跟着淡下去。「测试连接」不淡：
        # 那是主人亲手点的一下，不看这个开关（ai.client.test_connection 也这么想）
        self.ai_enabled = _Switch(config.ai.enabled)
        self.ai_enabled.toggled.connect(self._sync_ai_rows)
        self.ai_enabled.toggled.connect(lambda _on: self._queue_save())

        self._sect(box, "sect_ai_master", first=True)
        self._rows(
            box,
            self._row_block(
                "set_ai_enabled", self.ai_enabled, "set_ai_enabled_hint", keys=(("ai", "enabled"),)
            ),
        )
        self._sect(box, "sect_model")
        provider_row = self._row_block(
            "set_provider", self.provider, "set_provider_hint", keys=(("ai", "provider"),)
        )
        base_row = self._row("api_base", self.api_base, keys=(("ai", "api_base"),))
        model_row = self._row("model", self.model, keys=(("ai", "model"),))
        reply_row = self._row(
            "reply_max_chars", self.reply_max_chars, keys=(("ai", "reply_max_chars"),)
        )
        daily_row = self._row(
            "daily_lines",
            daily_ctl,
            keys=(("ai", "daily_lines_enabled"), ("ai", "daily_lines_count")),
        )
        self._rows(
            box,
            provider_row,
            base_row,
            model_row,
            reply_row,
            key_row,
            daily_row,
            self._row_block("test_row", test_ctl, "key_privacy_hint"),
        )
        self._ai_rows = (provider_row, base_row, model_row, reply_row, key_row, daily_row)
        self._sync_ai_rows()
        # 对话记录只存在这台电脑上。没人给数条数的办法就不出这一行
        if self._chat_count_fn is not None:
            self.history_label = QLabel("")
            history_ctl = QWidget()
            history_row = QHBoxLayout(history_ctl)
            history_row.setContentsMargins(0, 0, 0, 0)
            self.history_clear = None
            if self._clear_chat_history is not None:
                self.history_clear = QPushButton()
                self.history_clear.clicked.connect(self._on_clear_chat_history)
                self._put(self.history_clear.setText, "set_chat_history_clear")
                history_row.addWidget(self.history_clear)
            box.addWidget(self._live_row(self.history_label, history_ctl))
        box.addStretch(1)
        return page

    def _sync_ai_rows(self) -> None:
        """AI 的总开关管着的那几行：关了就整行淡下去（标签一起），开了恢复。"""
        self._set_rows_enabled(self._ai_rows, self.ai_enabled.isChecked())

    def _live_row(self, label: QLabel, ctl: QWidget) -> QFrame:
        """一行：左边是一个现成的标签（文字自己会变，比如带着条数），右边是控件。"""
        frame, row = self._bare_row()
        frame.setProperty("settingRow", True)
        row.setSpacing(16)
        row.addWidget(label, 1)
        row.addWidget(ctl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return frame

    def _on_provider_chosen(self, index: int) -> None:
        """下拉选了一家：地址和模型换成这家预设的，然后落盘。选「自定义」不动框里的字。"""
        preset = providers.provider_by_id(str(self.provider.itemData(index) or ""))
        if preset is not None:
            self.api_base.setText(preset.base_url)
            # LM Studio 的模型看本机装了哪个，预设里没有名字：框里留着原来的，想用哪个自己填。
            # 清空的话落盘时会悄悄回退成原来的那个，框里和文件里就对不上了
            if preset.model:
                self.model.setText(preset.model)
            self._queue_save()
        self._refresh_extra_body()
        self._refresh_key_hint()

    def _on_api_base_changed(self, text: str) -> None:
        """地址框里的字变了：对得上哪家预设，下拉就指到哪家；对不上就回到「自定义」。
        这里只动下拉，不回填地址（回填只在选下拉那一项的时候发生）。"""
        chosen = providers.provider_for(text.strip()).id
        if chosen != self.provider.currentData():
            self.provider.blockSignals(True)
            self.provider.setCurrentIndex(max(0, self.provider.findData(chosen)))
            self.provider.blockSignals(False)
        self._refresh_extra_body()
        self._refresh_key_hint()

    def _refresh_extra_body(self) -> None:
        """接口地址变了、「请求的额外字段」那个框又没动过：框里换成现在认下来的那份。

        没动过的时候这一项按地址自动带（文件里自己写过的一份除外）。不跟着换的话，
        从智谱换到别家以后框里还摆着智谱那一份，看上去像还在带着，其实早就不带了。"""
        if self._extra_body_edited:
            return  # 动过了就是主人自己写的，换服务商也不跟着变
        if self._original.ai.extra_body != auto_extra_body(self._original.ai.api_base):
            value = self._original.ai.extra_body  # 文件里自己写的：照它来
        else:
            api_base = self.api_base.text().strip() or self._original.ai.api_base
            value = auto_extra_body(api_base)
        self.extra_body.setText(_compact_json(value))
        self._extra_body_shown = self.extra_body.text()  # 程序摆上去的，不算主人改的

    def _refresh_key_hint(self) -> None:
        """Key 行的说明：地址指向本机（Ollama、LM Studio）就不用 Key，对话也不出这台电脑。"""
        key = (
            "set_api_key_local_hint"
            if providers.is_local(self.api_base.text())
            else "ai_optional_hint"
        )
        self._key_hint.setText(i18n.tr(key))

    def _refresh_chat_history(self) -> None:
        """对话记录有几条：每次露出窗口、换语言、清空之后都重新数一遍。
        数不出来就说数不出来，不摆一个假的 0。"""
        if self._chat_count_fn is None:
            return
        try:
            self._chat_count = max(0, int(self._chat_count_fn()))
        except Exception:  # noqa: BLE001 - 数不出来只影响这一行小字
            log.exception("数对话记录有几条时出错")
            self._chat_count = None
        if self._chat_count is None:
            self.history_label.setText(i18n.tr("set_chat_history_unread"))
        else:
            self.history_label.setText(i18n.tr("set_chat_history", n=self._chat_count))
        if self.history_clear is not None:
            # 一条都没有就没得可清；数不出来的时候留着（清不成它会说）
            self.history_clear.setEnabled(self._chat_count is None or self._chat_count > 0)

    def _on_clear_chat_history(self) -> None:
        """「清空」：先问一句（回车和 Esc 都落在「取消」上），点了「清空」才真的删。"""
        if self._clear_chat_history is None:
            return
        if not _confirm(
            self,
            "set_chat_history_clear_title",
            "set_chat_history_clear_text",
            "set_chat_history_clear",
        ):
            return
        try:
            ok = bool(self._clear_chat_history())
        except Exception:  # noqa: BLE001 - 清不掉只说一声，窗口不受影响
            log.exception("清空对话记录时出错")
            ok = False
        self._refresh_chat_history()
        if ok:
            self._flash_saved(i18n.tr("set_chat_history_cleared"))
        else:
            self._fail_status(i18n.tr("set_chat_history_clear_failed"))

    # ------------------------------------------------------------ 高级页
    def _advanced_page(self, config: AppConfig) -> QWidget:
        """平时用不着的那几样，单独放一页，别的页才挤不着滚：配置的导入和导出、
        对话的高级选项（最长等多久、回复预算、请求的额外字段）、在别处改的设置清单。"""
        page, box = self._page()

        self.import_btn = QPushButton()
        self.import_btn.clicked.connect(self._import_config)
        self._put(self.import_btn.setText, "import_config")
        self.export_btn = QPushButton()
        self.export_btn.clicked.connect(self._export_config)
        self._put(self.export_btn.setText, "export_config")
        transfer = QWidget()
        transfer_row = QHBoxLayout(transfer)
        transfer_row.setContentsMargins(0, 0, 0, 0)
        transfer_row.setSpacing(8)
        transfer_row.addWidget(self.import_btn)
        transfer_row.addWidget(self.export_btn)

        # 最长等多久：整数秒，范围和读配置时认的一样（3 到 120）
        self.timeout = self._spin(3, 120, config.ai.timeout_sec, "unit_sec")
        self.timeout.valueChanged.connect(lambda _value: self._queue_save())

        # 回复预算：开关开着就是「自动」（按台词长度推），关了才用框里的数。范围也是读配置时
        # 认的那一段（64 到 8192）——1 到 63 写进去也会被改成 64，不如干脆给不出
        self.max_tokens_auto = _Switch(config.ai.max_tokens is None)
        self.max_tokens = self._spin(
            64, 8192, config.ai.max_tokens or 64, "unit_tokens", width=MAX_TOKENS_WIDTH
        )
        self.max_tokens.setSingleStep(64)
        self.max_tokens.valueChanged.connect(lambda _value: self._queue_save())
        self.max_tokens_auto.toggled.connect(lambda auto: self.max_tokens.setEnabled(not auto))
        self.max_tokens_auto.toggled.connect(lambda _on: self._queue_save())
        self.max_tokens.setEnabled(config.ai.max_tokens is not None)
        auto = QLabel()
        set_scaled_style(auto, NOTE_CSS)
        self._put(auto.setText, "set_auto")
        budget = QWidget()
        budget_row = QHBoxLayout(budget)
        budget_row.setContentsMargins(0, 0, 0, 0)
        budget_row.setSpacing(8)
        budget_row.addWidget(self.max_tokens_auto)
        budget_row.addWidget(auto)
        budget_row.addWidget(self.max_tokens)

        # 请求的额外字段：一个 JSON 对象。写得不合法就在行下面报红字，上一次合法的留着
        self._extra_body_edited = False
        self._extra_body_value: dict = dict(config.ai.extra_body)
        self.extra_body = QLineEdit(_compact_json(config.ai.extra_body))
        self._extra_body_shown = self.extra_body.text()
        self.extra_body.setClearButtonEnabled(True)
        self.extra_body.setFixedWidth(280)  # 和 AI 页那几个文本框右缘一条线
        self.extra_body.editingFinished.connect(self._on_extra_body_edited)
        extra_row = self._row_block(
            "set_extra_body", self.extra_body, "set_extra_body_hint", keys=(("ai", "extra_body"),)
        )
        self._extra_body_note = self._note("")
        self._extra_body_note.setObjectName("extraBodyNote")
        set_scaled_style(self._extra_body_note, NOTE_ERROR_CSS)
        self._extra_body_note.hide()  # 写得合法就不占地方
        extra_row.layout().addWidget(self._extra_body_note)

        self._sect(box, "sect_config_file", first=True)
        self._rows(box, self._row_block("set_transfer", transfer, "set_transfer_hint"))
        if self._backup_to is not None and self._restore_from is not None:
            # 备份与迁移：存档加配置装进一份带密码的文件，换电脑、重装系统时带走
            self.backup_btn = QPushButton()
            self.backup_btn.clicked.connect(self._backup_now)
            self._put(self.backup_btn.setText, "backup_btn")
            self.restore_btn = QPushButton()
            self.restore_btn.clicked.connect(self._import_backup)
            self._put(self.restore_btn.setText, "import_backup_btn")
            pair = QWidget()
            pair_row = QHBoxLayout(pair)
            pair_row.setContentsMargins(0, 0, 0, 0)
            pair_row.setSpacing(8)
            pair_row.addWidget(self.backup_btn)
            pair_row.addWidget(self.restore_btn)
            self._sect(box, "sect_backup")
            self._rows(box, self._row_block("set_backup", pair, "set_backup_hint"))
        # 网盘文件夹同步：存档镜像到网盘的同步文件夹，两台电脑上是同一只（state/sync.py）。
        # 说明和选好的文件夹共用一行小字，页才不会撑出滚动条
        self._sync_folder = str(config.sync.folder)
        self.sync_switch = _Switch(config.sync.enabled)
        self.sync_switch.toggled.connect(lambda _on: self._queue_save())
        self.sync_pick = QPushButton()
        self.sync_pick.clicked.connect(self._pick_sync_folder)
        self._put(self.sync_pick.setText, "sync_pick")
        sync_pair = QWidget()
        sync_row = QHBoxLayout(sync_pair)
        sync_row.setContentsMargins(0, 0, 0, 0)
        sync_row.setSpacing(8)
        sync_row.addWidget(self.sync_switch)
        sync_row.addWidget(self.sync_pick)
        sync_row.addStretch(1)
        self._sect(box, "sect_sync")
        sync_line = self._row("set_sync", sync_pair, keys=(("sync", "enabled"), ("sync", "folder")))
        sync_cell = QWidget()
        sync_box = QVBoxLayout(sync_cell)
        sync_box.setContentsMargins(0, 0, 0, 0)
        sync_box.setSpacing(2)
        sync_box.addWidget(sync_line)
        self._sync_note = self._note("")
        self._sync_note.setObjectName("syncFolderNote")
        set_scaled_style(self._sync_note, NOTE_CSS)
        self._put(self._show_sync_folder, "set_sync_hint")
        sync_box.addWidget(self._sync_note)
        self._rows(box, sync_cell)
        self._sect(box, "sect_ai_advanced")
        self._rows(
            box,
            self._row_block(
                "set_timeout", self.timeout, "set_timeout_hint", keys=(("ai", "timeout_sec"),)
            ),
            self._row_block(
                "set_max_tokens", budget, "set_max_tokens_hint", keys=(("ai", "max_tokens"),)
            ),
            extra_row,
        )
        if CHANGED_ELSEWHERE:
            self._sect(box, "sect_elsewhere")
            self._rows(box, *self._elsewhere_rows())
        box.addStretch(1)
        return page

    def _elsewhere_rows(self) -> List[QWidget]:
        """「在别处改」的清单：去哪儿改、一句说明，右边灰字是它在配置里的键名。

        同一个地方改、同一句说明的几项并成一行（小窝的四项就是这样：四行一样的话
        是啰嗦，不是清楚），键名挨个写在右边。"""
        rows = []
        groups: Dict[Tuple[str, str], List[str]] = {}
        for (section, key), where_key, hint_key in CHANGED_ELSEWHERE:
            groups.setdefault((where_key, hint_key), []).append(f"{section}.{key}")
        for (where_key, hint_key), names in groups.items():
            rows.append(self._row_block(where_key, self._note("  ".join(names)), hint_key))
        return rows

    def _on_extra_body_edited(self) -> None:
        """「请求的额外字段」改完了（回车或者点到别处）：得是一个 JSON 对象才算数。

        写得不合法就在那一行下面照实说，上一次合法的内容留着、不落盘；清空就是「什么都不额外带」。"""
        text = self.extra_body.text().strip()
        bad = self._extra_body_problem(text)
        was_hidden = self._extra_body_note.isHidden()
        self._extra_body_note.setVisible(bad)
        if was_hidden != self._extra_body_note.isHidden():
            self._fit_height()  # 红字出了或者收了，行高跟着变
        if bad:
            self._extra_body_note.setText(i18n.tr("set_extra_body_bad"))
        if bad or text == self._extra_body_shown:
            return
        self._extra_body_shown = text
        self._extra_body_value = {} if not text else json.loads(text)
        self._extra_body_edited = True
        self._queue_save()

    @staticmethod
    def _extra_body_problem(text: str) -> bool:
        """这段字当不成一个 JSON 对象就是有问题。空串没问题：就是什么都不额外带。"""
        if not text:
            return False
        try:
            return not isinstance(json.loads(text), dict)
        except (ValueError, RecursionError):
            return True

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
            self._put(lambda text: spin.setSuffix(f" {text}"), unit_key, owner=spin)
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

    # ------------------------------------------------------------ 配置带得走：导出、导入
    def _backup_now(self) -> None:
        """「备份到文件…」：选个位置、设一个密码，存档加配置一起装进一份带密码的文件。
        备份里不带 AI 的 Key。"""
        if not self._flush_save():
            return  # 界面上刚改的先落盘，备份带走的是此刻的样子
        path = self._ask_backup_path()
        if path is None:
            return
        password = _PasswordDialog.ask(self, twice=True)
        if not password:
            return
        reason = self._backup_to(str(path), password)
        if reason is None:
            self._flash_saved(i18n.tr("backup_done", name=path.name))
        else:
            self._fail_status(i18n.tr(reason))

    def _show_sync_folder(self, hint: Optional[str] = None) -> None:
        """同步那一行底下的说明：说明文案在前，选好的文件夹跟在后头一行。"""
        text = hint if hint is not None else i18n.tr("set_sync_hint")
        if self._sync_folder:
            self._sync_note.setText(f"{text}\n{self._sync_folder}")
        else:
            self._sync_note.setText(text)

    def _pick_sync_folder(self) -> None:
        """选同步文件夹：对话框里挑一个，挑完立刻记下、显示出来。"""
        start = self._sync_folder or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, i18n.tr("sync_dialog_title"), start)
        if not chosen:
            return
        self._sync_folder = chosen
        self._show_sync_folder()
        self._queue_save()

    def _ask_backup_path(self) -> Optional[Path]:
        """备份到哪儿：文件对话框自己起名，没写扩展名的补上 ``.desklingbak``。"""
        name, _chosen = QFileDialog.getSaveFileName(
            self,
            i18n.tr("backup_dialog_title"),
            str(Path.home() / BACKUP_FILE_NAME),
            i18n.tr("backup_file_filter"),
            "",
            QFileDialog.Option.DontConfirmOverwrite,
        )
        if not name:
            return None
        path = Path(name)
        suffix = ".desklingbak"
        return path if path.suffix.lower() == suffix else path.with_name(path.name + suffix)

    def _import_backup(self) -> None:
        """「从备份导入…」：先问明白会发生什么（替换现在的存档，现在的自动留一份，
        下次启动生效），再输密码。密码错了只说密码不对，什么都不动。"""
        name, _chosen = QFileDialog.getOpenFileName(
            self,
            i18n.tr("import_backup_dialog_title"),
            str(Path.home()),
            i18n.tr("backup_file_filter"),
        )
        if not name:
            return
        if not _confirm(
            self,
            "import_backup_confirm_title",
            "import_backup_confirm_text",
            "import_backup_confirm_accept",
        ):
            return
        password = _PasswordDialog.ask(self, twice=False)
        if not password:
            return
        reason = self._restore_from(name, password)
        if reason is None:
            self._flash_saved(i18n.tr("import_queued"))
        else:
            self._fail_status(i18n.tr(reason))

    def _export_config(self) -> None:
        """「导出配置…」：把 config.json 另存一份，换电脑、重装、备份都用它。

        Key 默认打码成 ***；要带明文，得在接下来那一问里自己选。输入框里刚敲完、还在防抖里
        没落盘的先落盘：导出的就是界面上此刻的设置。"""
        path = self._ask_export_path()
        if path is None:
            return
        if not self._flush_save():
            return  # 没落盘成：状态条里已经说了原因，先别谈导出
        if path.exists() and not _confirm(
            self,
            "export_overwrite_title",
            "export_overwrite_text",
            "export_overwrite",
            name=path.name,
        ):
            return
        include_key = False
        if self._has_real_key():
            include_key = _ask_key(self)
            if include_key is None:
                return  # 不导出了
        try:
            text = export_settings(
                self._home / paths.CONFIG_FILE, self.values(), include_key=include_key
            )
            write_export(path, text)
        except (OSError, ValueError, TypeError, RecursionError) as e:
            log.exception("导出配置失败: %s", path)
            reason = getattr(e, "strerror", None) or str(e)
            self._fail_status(i18n.tr("export_failed", reason=reason))
            return
        self._flash_saved(i18n.tr("export_done", name=path.name))

    def _ask_export_path(self) -> Optional[Path]:
        """导出到哪儿：文件对话框里自己起名，没写扩展名的补上 .json。

        同名的文件已经在时对话框不替我们拦（那一问是系统自己的话，不跟界面语言走）：
        覆盖之前由 _export_config 用自己的话问一句。"""
        name, _chosen = QFileDialog.getSaveFileName(
            self,
            i18n.tr("export_dialog_title"),
            str(Path.home() / EXPORT_FILE_NAME),
            i18n.tr("config_file_filter"),
            "",
            QFileDialog.Option.DontConfirmOverwrite,
        )
        if not name:
            return None
        path = Path(name)
        return path if path.suffix.lower() == ".json" else path.with_name(path.name + ".json")

    def _has_real_key(self) -> bool:
        """界面上现在有一个填了的 Key（不是空的，也不是样例值）。"""
        key = self.values().ai.api_key
        return bool(key) and not is_placeholder(key)

    def _import_config(self) -> None:
        """「导入配置…」：拿一份配置文件盖到现在这份上。

        文件里写了的项才改，没写的原样留着；文件里的 Key 是打码记号（或者是空的）时，
        这边的 Key 不动。坏的文件、不认识的键都用人话说清楚，不挡着程序起来。
        导入之后各页按新的配置原地重建。"""
        name, _chosen = QFileDialog.getOpenFileName(
            self, i18n.tr("import_dialog_title"), str(Path.home()), i18n.tr("config_file_filter")
        )
        if not name:
            return
        try:
            plan = plan_import(read_import_file(Path(name)))
        except ConfigImportError as e:
            self._pop(i18n.tr("import_failed_title"), self._import_error(e), warning=True)
            return
        notes = self._import_notes(plan)
        if not plan.changes:
            # 没有一样要改的：文件不动、窗口不重建，说一声就完了
            self._pop(i18n.tr("import_nothing_title"), notes or i18n.tr("import_nothing_text"))
            return
        if not _confirm(self, "import_confirm_title", "import_confirm_text", "import_confirm"):
            return
        # 还在防抖里没落盘的先落盘：导入是盖在上面的，盖之前这份得是完整的
        if not self._flush_save():
            return
        if not apply_import(self._home / paths.CONFIG_FILE, plan):
            self._pop(i18n.tr("import_failed_title"), i18n.tr("import_write_failed"), warning=True)
            return
        new_config = load_config(self._home)
        self._hotkey_failures.clear()  # 应用层会重新登记一遍快捷键，结果是新的
        before = fonts.text_factor()
        applied = True
        try:
            self._on_save(new_config, self.is_muted())
        except Exception:  # noqa: BLE001 - 应用出错也要让人看见
            log.exception("应用导入的设置时出错")
            applied = False
        self._reload(new_config)
        self._on_text_resized(before)  # 导进来的字号换了一档：窗口按新的一档重设一遍
        if not applied:
            # 文件已经导进去了，窗口也照它重建了。重建的时候状态条被重置成闲话，
            # 「没能立刻生效」那句得重新写上，不然看上去像什么都成了
            self._fail_status(i18n.tr("apply_failed"))
        if notes:
            self._pop(i18n.tr("import_notes_title"), notes)
        elif applied:
            self._flash_saved(i18n.tr("import_done"))

    def _pop(self, title: str, text: str, *, warning: bool = False) -> None:
        """弹一个只有「知道了」的框，说一件得让人看一眼的事。"""
        _notice(self, title, text, warning=warning)

    @staticmethod
    def _import_error(error: ConfigImportError) -> str:
        """坏文件用人话：哪一种坏说哪一种。JSON 写坏的报到第几行。"""
        words = {
            "empty": "import_err_empty",
            "unreadable": "import_err_unreadable",
            "too_big": "import_err_too_big",
            "bad_json": "import_err_bad_json",
            "not_object": "import_err_not_object",
        }
        if error.code == "bad_json" and error.line:
            return i18n.tr("import_err_bad_json_line", line=error.line)
        return i18n.tr(words.get(error.code, "import_err_unreadable"))

    def _import_notes(self, plan: ImportPlan) -> str:
        """导入之后要告诉人的几句话：哪些键不认识、没导进来，哪些值改正过，Key 是不是留着原来的。
        没什么要说的返回空串。"""
        lines = []
        if plan.unknown:
            lines.append(i18n.tr("import_unknown", keys=self._listed(plan.unknown)))
        if plan.corrected:
            lines.append(i18n.tr("import_corrected", keys=self._listed(plan.corrected)))
        if plan.masked_key:
            lines.append(i18n.tr("import_key_kept"))
        return "\n".join(lines)

    @staticmethod
    def _listed(keys: Sequence[str]) -> str:
        """一串键名摆成一行：最多列 IMPORT_LISTED 个，再多的只报个数。"""
        shown = ", ".join(str(key) for key in keys[:IMPORT_LISTED])
        if len(keys) > IMPORT_LISTED:
            shown += i18n.tr("import_more", n=len(keys) - IMPORT_LISTED)
        return shown

    def _reload(self, config: AppConfig) -> None:
        """导入了一份配置：各页按新的配置原地重建（每一页的控件都是照打开时的配置建的）。
        侧栏、搜索框、状态条不重建；开着搜索的话先收起来。"""
        self._save_timer.stop()  # 排着的落盘作废：那是重建之前的样子
        # 还在路上的「测试连接」「检查更新」不往新页面上送：它们回来要写的那几行已经不在了
        for worker, handler in (
            (self._ping, self._on_ping),
            (self._update_worker, self._on_update_done),
        ):
            if worker is not None:
                with contextlib.suppress(RuntimeError, TypeError):
                    worker.done.disconnect(handler)
        self._restore_rows()
        self._search.clear()
        current = self._content.currentIndex()
        self._content.blockSignals(True)
        try:
            for scroll in self._scrolls:
                self._content.removeWidget(scroll)
                scroll.hide()
                scroll.setParent(None)
                scroll.deleteLater()
            self._tr.clear()  # 登记的都是旧控件的回调
            self._sidebar_texts()
            self._build_pages(config, self.is_muted())
            self._content.setCurrentIndex(current)
        finally:
            self._content.blockSignals(False)
        self._original = config
        self._key_edited = False
        self._no_default_buttons()
        self._retranslate()
        self._on_page_switched(current)

    # ------------------------------------------------------------ 搜索
    def _run_search(self) -> None:
        """搜索框里的字变了。有字：各页里对得上的行搬到结果页，按原来的页分组；
        清空：各回各位。

        「对得上」是几个词都在这一行的字里找得到：标签和说明（中文、英文都算）、
        所在小节的名字、页名、它管着的配置键名。"""
        self._restore_rows()
        query = self._search.text().strip()
        if not query:
            self._shell.setCurrentIndex(0)
            self._fit_height()
            return
        terms = [term.casefold() for term in query.split()]
        result_box = self._result_page.layout()
        group_of = None
        total = 0
        for page_no, unit, texts in self._search_index():
            haystack = "\n".join(texts).casefold()
            if not all(term in haystack for term in terms):
                continue
            if group_of != page_no:
                group_of = page_no
                head = _group_header(i18n.tr(NAV_ITEMS[page_no][0]))
                self._result_groups.append(head)
                result_box.insertWidget(result_box.count() - 1, head)  # 都排在末尾那截空白前面
            box = self._pages[page_no].layout()
            self._moved.append((self._pages[page_no], unit, box.indexOf(unit)))
            box.removeWidget(unit)
            result_box.insertWidget(result_box.count() - 1, unit)
            total += 1
        self._result_head.setText(
            i18n.tr("search_count", n=total) if total else i18n.tr("search_none", query=query)
        )
        self._shell.setCurrentIndex(1)
        self._fit_height()

    def _restore_rows(self) -> None:
        """搜索搬走的行放回原来的页、原来的位置。搬走的次序倒着放回去，下标才对得上。"""
        for page, unit, at in reversed(self._moved):
            page.layout().insertWidget(at, unit)
        self._moved.clear()
        result_box = self._result_page.layout()
        for head in self._result_groups:
            result_box.removeWidget(head)
            head.deleteLater()
        self._result_groups.clear()
        self._result_head.setText("")

    def _leave_search(self) -> None:
        """点了侧栏的分类：搜索让位，各回各位，看那一页去。"""
        if self._search.text():
            self._search.clear()  # 文字一清，行就回去了，内容区也切回各页

    def _search_index(self) -> List[Tuple[int, QWidget, List[str]]]:
        """此刻每一行能被搜到的字，按页、按行序排好：(页下标, 行, 字)。"""
        languages = i18n.available()
        inside: Dict[int, QWidget] = {}  # 控件 → 它所在的行
        sections: Dict[int, QWidget] = {}  # 行 → 它上面最近的一个小节标题
        units: List[Tuple[int, QWidget]] = []
        for page_no, page in enumerate(self._pages):
            box = page.layout()
            sect: Optional[QWidget] = None
            for i in range(box.count()):
                widget = box.itemAt(i).widget()
                if widget is None:  # 空白、嵌套的布局不是行
                    continue
                if widget.objectName() == "sect":
                    sect = widget
                elif _is_row_unit(widget) and not widget.isHidden():
                    units.append((page_no, widget))
                    inside[id(widget)] = widget
                    inside.update((id(child), widget) for child in widget.findChildren(QWidget))
                    if sect is not None:
                        sections[id(widget)] = sect
        registered: Dict[int, List[Tuple[str, dict]]] = {}  # 控件 → 登记在它身上的词条
        for _setter, key, kw, owner in self._tr:
            if owner is not None:
                registered.setdefault(id(owner), []).append((key, kw))
        index = []
        for page_no, unit in units:
            texts = [i18n.translated(NAV_ITEMS[page_no][0], lang) for lang in languages]
            owners = [unit, *unit.findChildren(QWidget)]
            sect = sections.get(id(unit))
            if sect is not None:
                owners.append(sect)
            for owner in owners:
                for key, kw in registered.get(id(owner), ()):
                    texts += [i18n.translated(key, lang, **kw) for lang in languages]
            texts += _shown_texts(unit, self.api_key)
            keys_of_row = [keys for row, keys in self._key_rows if inside.get(id(row)) is unit]
            texts += [f"{section}.{key}" for keys in keys_of_row for section, key in keys]
            texts += [key for keys in keys_of_row for _section, key in keys]
            index.append((page_no, unit, texts))
        return index

    # ------------------------------------------------------------ 即时生效
    def _queue_save(self) -> None:
        """有一项变了：半秒内没再变就落盘（把连续的点按聚成一次写）。"""
        self._save_timer.start()

    def _apply(self) -> None:
        """把界面上的当前值写进配置文件并应用。任何一项改动最终都走到这里。

        返回成没成：没落盘、或者应用层出了错都算没成（原因已经写在状态条里）。"""
        cfg = self.values()
        changes = settings_values(cfg)
        if self._key_edited:
            changes["ai"]["api_key"] = cfg.ai.api_key
        if self._extra_body_edited:
            # 动过了才写。这是一个整体：框里是什么文件里就是什么，不和旧的一层层合并
            changes["ai"]["extra_body"] = Whole(cfg.ai.extra_body)
        for plugin_id in sorted(self._plugin_touched):
            # 你动过它问的东西的那条集成，这一段整个换掉：去掉的一行不会留在文件里
            changes["plugins"]["settings"][plugin_id] = Whole(
                dict(cfg.plugins.settings.get(plugin_id, {}))
            )
        before = fonts.text_factor()
        if not write_config(self._home / paths.CONFIG_FILE, changes):
            self._fail_status(i18n.tr("save_failed"))
            return False
        new_config = load_config(self._home)
        # 应用层会重新登记一遍快捷键，没登记上的它用 show_hotkey_failures 告诉这里。
        # 先把上一次的清掉，才不会一直挂着一句过期的「没设上」
        self._hotkey_failures.clear()
        try:
            self._on_save(new_config, self.is_muted())
        except Exception:  # noqa: BLE001 - 应用出错也要让人看见
            log.exception("应用新设置时出错")
            self._fail_status(i18n.tr("apply_failed"))
            return False
        self._refresh_hotkey_notes()
        self._on_text_resized(before)
        self._flash_saved()
        if self._plugin_state:
            # 宿主刚把改了设置的集成重起：先照它这会儿说的换一遍（多半是「正在起来」），
            # 等它起来了再看一眼。窗口在那之前关了，这一眼就不看了
            self._refresh_plugin_rows()
            QTimer.singleShot(PLUGIN_STATE_DELAY_MS, self._refresh_plugin_rows)
        return True

    def _flush_save(self) -> bool:
        """输入框里刚敲完、还在防抖里没落盘的先落盘：导出（或者别的要读「现在的设置」的事）
        拿到的才是界面上此刻的样子。没有排着的就什么都不做。返回成没成。"""
        if not self._save_timer.isActive():
            return True
        self._save_timer.stop()
        return self._apply()

    def _on_text_size(self, _index: int) -> None:
        """换一档字号：马上落盘，不等防抖（和换语言一样，这是要立刻看见的事）。"""
        self._save_timer.stop()
        self._apply()

    def _on_text_resized(self, before: float) -> None:
        """应用层刚把全局字号换了一档（保存前后各读一次倍数，对不上就是换了）：窗口里设过
        字体、样式表的控件按新的一档重设一遍，再按新的行高收放窗口。布局要等一轮事件
        才按新字体重新量，所以再补一次。"""
        if before == fonts.text_factor():
            return
        fonts.refresh_text(self, before)
        self._fit_height()
        QTimer.singleShot(0, self._fit_height)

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
        api_base = self.api_base.text().strip() or self._original.ai.api_base
        raw["ai"].update(
            # 哪家服务商以写进去的地址为准（和读配置时认的办法同一个）
            provider=providers.provider_for(api_base).id,
            api_base=api_base,
            model=self.model.text().strip() or self._original.ai.model,
            api_key=self.api_key.text().strip(),
            enabled=self.ai_enabled.isChecked(),
            reply_max_chars=self.reply_max_chars.value(),
            timeout_sec=float(self.timeout.value()),
            max_tokens=None if self.max_tokens_auto.isChecked() else self.max_tokens.value(),
            daily_lines_enabled=self.daily_lines.isChecked(),
            daily_lines_count=self.daily_count.value(),
        )
        if self._extra_body_edited:
            raw["ai"]["extra_body"] = dict(self._extra_body_value)
        elif self._original.ai.extra_body != auto_extra_body(self._original.ai.api_base):
            # 没动过，可文件里明明写了和「按服务商自动带」不一样的一份：那是主人自己写的，
            # 换了服务商也照它来
            raw["ai"]["extra_body"] = dict(self._original.ai.extra_body)
        # 其余（没动过、文件里也没另写）这里什么都不放：读的时候按现在选的服务商自动带，
        # 和读文件是同一个规矩。写了反而会把它钉死在文件里
        raw["sleep"].update(auto_min=lo, auto_max=hi, idle_sleep_sec=float(self.idle_sleep.value()))
        raw["health"].update(
            sitting=self.health_sitting.isChecked(),
            water=self.health_water.isChecked(),
            eyes=self.health_eyes.isChecked(),
        )
        quiet_on = self.quiet.isChecked()
        raw["behavior"].update(
            nap_chance=self.nap_chance.value() / 100.0,
            random_call_interval=float(self.call_interval.value()),
            festivals_enabled=self.festivals.isChecked(),
            achievements_enabled=self.achievements.isChecked(),
            hourly_line_budget=self.hourly_budget.value(),
            line_dedup_enabled=self.line_dedup.isChecked(),
            quiet_hours_start=self._quiet_value(self.quiet_start, quiet_on),
            quiet_hours_end=self._quiet_value(self.quiet_end, quiet_on),
            focus_mode=self.focus_mode.isChecked(),
            flag_guard=self.flag_guard.isChecked(),
            return_ritual=self.return_ritual.isChecked(),
            bedtime_enabled=self.bedtime.isChecked(),
            bedtime_weekday=self.bedtime_weekday.hhmm(),
            bedtime_weekend=self.bedtime_weekend.hhmm(),
            memory_enabled=self.memory.isChecked(),
            weekly_report=self.weekly_report.isChecked(),
        )
        # 集成：开关照界面上的；你答过的那些，动过的那条集成按界面上的来（按声明洗过），
        # 没动过的原样留着
        raw["plugins"]["enabled"] = list(self.plugins_enabled())
        raw["plugins"]["settings"] = self.plugin_settings()
        raw["ui"].update(
            language=self.current_language(),
            text_size=self.text_size.currentData(),
            high_contrast=self.high_contrast.isChecked(),
        )
        raw["hotkeys"].update(
            enabled=self.hotkeys_on.isChecked(),
            # 认不出的写法不写进去，配置里原样留着原来的那个
            **{action: self._hotkey_value(action) for action, _key in HOTKEY_ACTIONS},
            ignore_fullscreen=self.hotkeys_fullscreen.isChecked(),
        )
        raw["update"]["auto_check"] = self.update_auto.isChecked()
        raw["packs"]["enabled"] = list(self.packs_enabled())
        raw["sound"]["volume"] = self.volume.value() / 100.0
        raw["sound"]["voice"] = self.voice_say.isChecked()
        raw["pomodoro"].update(
            work_min=self.pomodoro_work.value(), break_min=self.pomodoro_break.value()
        )
        raw["sync"].update(enabled=self.sync_switch.isChecked(), folder=self._sync_folder)
        return config_from_dict(raw, env={})

    # ------------------------------------------------------------ 测试连接
    def _test_connection(self) -> None:
        """「测试连接」：在一条线程上真的发一句很短的话（会联网，只在点这个按钮时发生）。
        结果写回原位；等着的时候按钮先灰掉，免得连点起好几条线程。"""
        if self._ping is not None and self._ping.isRunning():
            return
        cfg = self.values()
        # 不看总开关（那是主人亲手点的一下，ai.client.test_connection 也这么想）：
        # 只看 Key 像不像真的。地址指向本机的模型不用 Key
        if not (cfg.ai.local or not is_placeholder(cfg.ai.api_key)):
            self.ping_status.setText(i18n.tr("need_key"))
            self.ping_status.setStyleSheet(f"color: {ERROR};")
            return
        self.ping_status.setText(i18n.tr("connecting"))
        self.ping_status.setStyleSheet("")
        self.test_btn.setEnabled(False)
        self._ping = _PingWorker(cfg.ai)
        self._ping.done.connect(self._on_ping)
        self._ping.start()

    def _on_ping(self, message: str, ok: bool) -> None:
        self.ping_status.setText(message)
        self.ping_status.setStyleSheet("" if ok else f"color: {ERROR};")
        self.test_btn.setEnabled(True)

    # ------------------------------------------------------------ 关闭
    def closeEvent(self, event) -> None:
        if self._ping is not None and self._ping.isRunning():
            self._ping.wait(1500)
        super().closeEvent(event)

    def reject(self) -> None:
        if self._ping is not None and self._ping.isRunning():
            self._ping.wait(1500)
        super().reject()

"""托盘图标：给桌宠一个不碍事的总开关。macOS 上在菜单栏右侧，Windows 上在任务栏右下角。

图标就是当前桌宠自己的头像，睡着的时候换成闭眼的，换了角色跟着换。点一下弹出菜单。
它在专注模式里安静陪你的时候，头像左下角多一枚小圆标（一本翻开的小书）。
鼠标停在上头看到的提示语是「应用名 · 它的名字」；你给它起过名，这里就是那个名。
"""

from __future__ import annotations

import logging
from typing import Callable, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from deskling import APP_NAME
from deskling.core import i18n
from deskling.layout import ART_DY, SW
from deskling.ui import icons
from deskling.ui.menu import ExtraItem, extra_actions, feed_menu, pomodoro_text
from deskling.ui.update import open_release_page

log = logging.getLogger(__name__)

SIZES = (16, 22, 32, 44)  # 逻辑像素。位图本身是 2 倍大小，高分屏上才清楚
SCALE = 2

# 专注角标：一枚奶油色的小圆牌，左下角压在头像上。颜色取 DESIGN.md 里的
# （放左下角是看了三只内置角色定的：右上角有耳朵，右下角压着鸭嘴和企鹅的喙，
# 左上和顶上是蝴蝶结和呆毛）。
# tray-icon（fur-cream 的底）和 ink（小书的颜色），描边是气泡那圈暖褐
BADGE_RATIO = 0.46  # 角标直径 / 图标边长
BADGE_FILL = "#fff0de"
BADGE_EDGE = "#5a463a"
BADGE_INK = "#2f2c42"

# 托盘头像取的是造型画布上「脸」的那一块（画面坐标 x, y, 宽, 高，乘 SCALE 是设备像素；
# 渲染时画作整体平移了 layout.ART_DX / ART_DY，这里已经是画布坐标）。
# 新增角色后在这里登记它的脸在哪；没登记的用画布上方居中的一块兜底。
_HEAD_RECTS = {
    "cat": (75, 12, 68, 76),  # 耳朵尖贴着顶边，带一截肩膀
    "duck": (79, 12, 70, 78),  # 嘴要完整：头 + 嘴 + 一截身子
    "penguin": (84, 12, 68, 76),  # 喙要完整：头 + 喙 + 围巾带；呆毛和蝴蝶结贴着顶边
}


def make_icon(
    awake: bool = True,
    character: Optional[str] = None,
    variant: Optional[str] = None,
    focus: bool = False,
) -> QIcon:
    """用当前角色的头像做托盘图标。character 省略时用默认角色。需要在 QApplication 创建之后调用。

    ``focus`` 为真时在左下角盖一枚专注角标，各个尺寸都有。
    """
    from deskling.characters import get
    from deskling.render.poses import POSES
    from deskling.render.sprites import render_frame

    ch = get(character)
    pose = POSES["idle" if awake else "blink"][0]
    frame = render_frame(ch, ch.variant(variant).id, pose).toImage()
    from deskling import packs

    # 内置角色登记过；模板角色的裁剪框在资源包里按体型算好；都没有就兜底居中
    rect = _HEAD_RECTS.get(ch.id) or packs.head_rect_for(ch.id) or ((SW - 68) // 2, ART_DY, 68, 76)
    x, y, w, h = rect
    head = frame.copy(x * SCALE, y * SCALE, w * SCALE, h * SCALE)
    icon = QIcon()
    for size in SIZES:
        image = head.scaled(size * SCALE, size * SCALE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if focus:
            image = _focus_badge(image)
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(SCALE)
        icon.addPixmap(pixmap)
    return icon


def _focus_badge(image: QImage) -> QImage:
    """在头像左下角盖一枚专注角标：奶油色的圆、暖褐的边，中间一本翻开的小书。

    书是拿坐标画的，不走 emoji——菜单栏图标只有十几个点大，位图字体在这会儿最不可靠。
    头像是 2 倍图（devicePixelRatio = 2），QPainter 认的是逻辑像素，所以比例一律按
    逻辑边长算。
    """
    ratio = image.devicePixelRatio() or 1.0
    side = max(image.width(), image.height()) / ratio  # 头像比宽略高，按长边算比例
    radius = max(1.5, side * BADGE_RATIO / 2)
    margin = max(0.5, side * 0.04)
    center = QPointF(radius + margin, image.height() / ratio - radius - margin)
    edge = max(0.5, side * 0.035)
    pen = QPen(
        QColor(BADGE_EDGE),
        edge,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )

    # 一本翻开的小书：左右两页，页脚在中间拢住，书口向两边微微翘起；再一笔书脊
    book = QPainterPath()
    r = radius
    book.moveTo(0.0 * r, 0.46 * r)
    book.lineTo(-0.60 * r, 0.20 * r)
    book.lineTo(-0.60 * r, -0.34 * r)
    book.lineTo(0.0 * r, -0.10 * r)
    book.lineTo(0.60 * r, -0.34 * r)
    book.lineTo(0.60 * r, 0.20 * r)
    book.lineTo(0.0 * r, 0.46 * r)
    book.moveTo(0.0 * r, -0.10 * r)
    book.lineTo(0.0 * r, 0.46 * r)
    book.translate(center.x(), center.y())

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(pen)
    painter.setBrush(QColor(BADGE_FILL))
    painter.drawEllipse(center, radius, radius)
    pen.setColor(QColor(BADGE_INK))
    pen.setWidthF(max(0.5, side * 0.03))
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(book)
    painter.end()
    return image


class TrayIcon(QSystemTrayIcon):
    def __init__(
        self,
        *,
        is_hidden: Callable[[], bool],
        set_hidden: Callable[[bool], None],
        is_muted: Callable[[], bool],
        set_muted: Callable[[bool], None],
        toggle_chat: Optional[Callable[[], None]] = None,
        open_settings: Optional[Callable[[], None]] = None,
        quit_app: Callable[[], None],
        character: Optional[str] = None,
        variant: Optional[str] = None,
        pet_name: Optional[Callable[[], str]] = None,
        toggle_focus: Optional[Callable[[bool], None]] = None,
        is_focus: Optional[Callable[[], bool]] = None,
        toggle_pomodoro: Optional[Callable[[], None]] = None,
        pomodoro_active: Optional[Callable[[], bool]] = None,
        pomodoro_remaining: Optional[Callable[[], int]] = None,
        toggle_festivals: Optional[Callable[[bool], None]] = None,
        festivals_enabled: Optional[Callable[[], bool]] = None,
        feed_items: Optional[Callable[[], Sequence[Sequence[str]]]] = None,
        feed: Optional[Callable[..., None]] = None,
        extras: Optional[Callable[[], Sequence[ExtraItem]]] = None,
        parent=None,
    ) -> None:
        """
        下面几个都靠回调，不传菜单里就不出那一项：
        ``toggle_focus`` / ``is_focus``            「专注模式」（可勾选），语义同右键菜单
        ``toggle_pomodoro`` / ``pomodoro_active`` / ``pomodoro_remaining``
                                                   「开始 / 停止番茄钟（还剩 mm:ss）」
        ``toggle_festivals`` / ``festivals_enabled`` 「节日模式」（可勾选）
        ``feed_items`` / ``feed``                  「喂它吃点东西」子菜单，语义同右键菜单
        ``extras``                                 此刻才有的几样：[(图标, 文字, 点下去做的事), ...]
        ``pet_name``                                它叫什么，每次现问；提示语里带上，空的就是没起名

        勾选状态、吃的和剩余时间每次弹出菜单时现问；也可以不等它问，状态一变就调
        :meth:`set_focus` / :meth:`set_pomodoro` / :meth:`set_festivals` 推过来。
        接了 ``is_focus`` 的，以它为准（推过来的值只当「变了，去问一下」的提醒）。
        """
        self._character = character
        self._variant = variant
        self._awake = True
        # 接了 is_focus：一上来就问一遍，省得多画一次头像
        self._focus = bool(is_focus()) if is_focus is not None else False
        super().__init__(self._current_icon(), parent)
        self.setToolTip(APP_NAME)
        self._is_hidden = is_hidden
        self._set_hidden = set_hidden
        self._is_muted = is_muted
        self._set_muted = set_muted
        self._toggle_chat = toggle_chat
        self._open_settings = open_settings
        self._quit_app = quit_app
        self._toggle_focus = toggle_focus
        self._is_focus = is_focus
        self._toggle_pomodoro = toggle_pomodoro
        self._pomodoro_active = pomodoro_active
        self._pomodoro_remaining = pomodoro_remaining
        self._toggle_festivals = toggle_festivals
        self._festivals_enabled = festivals_enabled
        self._feed_items = feed_items
        self._feed = feed
        self._extras = extras
        self._pet_name = pet_name
        self._pomodoro: Tuple[bool, int] = (False, 0)  # (进行中, 还剩几秒)
        self._festivals = False
        self._update: Optional[Tuple[str, str]] = None  # (版本号, Release 页地址)
        self._refresh_tooltip()  # 一开始就在专注模式里的话，提示语也从一开始就带上那一句

        self._menu = QMenu()
        self._menu.aboutToShow.connect(self._rebuild_menu)
        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)

    def set_awake(self, awake: bool) -> None:
        """跟着桌宠的状态换图标：醒着睁眼，睡着闭眼。"""
        if awake != self._awake:
            self._awake = awake
            self.setIcon(self._current_icon())

    def set_character(self, character_id: Optional[str]) -> None:
        """换了角色就换头像。"""
        if character_id and character_id != self._character:
            self._character = character_id
            self.setIcon(self._current_icon())

    def set_variant(self, variant_id: Optional[str]) -> None:
        """换了形态就换头像（睫毛、蝴蝶结会变）。"""
        if variant_id and variant_id != self._variant:
            self._variant = variant_id
            self.setIcon(self._current_icon())

    def set_focus(self, on: bool) -> None:
        """进出专注模式：头像角上盖上或摘掉那本小书，提示语跟着换。

        接了 ``is_focus`` 的以它为准：头像、提示语、菜单里的勾永远说的是同一件事。
        """
        on = self._ask_focus(on)
        if on == self._focus:
            return
        self._focus = on
        self.setIcon(self._current_icon())
        self._refresh_tooltip()

    def set_pomodoro(self, active: bool, remaining: int = 0) -> None:
        """番茄钟开始、停止、或者走到下一阶段：记下状态，菜单里的字跟着换。"""
        self._pomodoro = (bool(active), max(0, int(remaining)))
        self.refresh_menu()

    def set_festivals(self, on: bool) -> None:
        """节日模式开关变了：记下状态，菜单里的勾跟着换。"""
        self._festivals = bool(on)
        self.refresh_menu()

    def refresh_menu(self) -> None:
        """把菜单现搭一份。菜单平时是弹出之前才搭，所以不弹出也想知道它长什么样、
        或者刚推过来一个新状态时，调这个。"""
        self._rebuild_menu()

    def set_update_available(self, version: str, url: str) -> None:
        """记下新版本。菜单是每次弹出时现搭的，下一次打开托盘菜单就会多这一行。"""
        self._update = (version, url)

    def _current_icon(self) -> QIcon:
        if self._focus:
            return make_icon(self._awake, self._character, self._variant, focus=True)
        return make_icon(self._awake, self._character, self._variant)

    def _refresh_tooltip(self) -> None:
        self.setToolTip(self._tooltip_text())

    def refresh_tooltip(self) -> None:
        """它改了名：提示语跟着换（头像不用动）。"""
        self._refresh_tooltip()

    def pet_name(self) -> str:
        """它叫什么（你给它起的名）。没接回调、或者还没起名，就是空的。"""
        if self._pet_name is None:
            return ""
        return str(self._pet_name() or "").strip()

    def _tooltip_text(self) -> str:
        """提示语：应用名、它的名字；专注模式里再带上它在安静陪着那一句。"""
        parts = [APP_NAME]
        if self.pet_name():
            parts.append(self.pet_name())
        if self._focus:
            parts.append(i18n.tr("tray_focus_tip"))
        return " · ".join(parts)

    def _ask_focus(self, pushed: bool) -> bool:
        """现在是不是专注模式：接了 ``is_focus`` 就以它为准，否则看推过来的值。"""
        if self._is_focus is not None:
            return bool(self._is_focus())
        return bool(pushed)

    def _pomodoro_state(self) -> Tuple[bool, int]:
        """番茄钟是不是在走、还剩几秒。优先现问，没接回调就看 ``set_pomodoro`` 记下的。"""
        active = (
            bool(self._pomodoro_active())
            if self._pomodoro_active is not None
            else self._pomodoro[0]
        )
        if not active:
            return False, 0
        if self._pomodoro_remaining is not None:
            return True, max(0, int(self._pomodoro_remaining()))
        return True, self._pomodoro[1]

    def _festivals_on(self) -> bool:
        if self._festivals_enabled is not None:
            return bool(self._festivals_enabled())
        return self._festivals

    def _rebuild_menu(self) -> None:
        """每次弹出之前现搭一份，所以永远是当前的状态（语言也永远是当前的）。"""
        menu = self._menu
        menu.clear()
        if self._is_focus is not None:
            # 接了 is_focus：弹出之前问一遍，头像和提示语别停在上一次的状态上
            self.set_focus(self._focus)
        hidden = self._is_hidden()
        hidden_icon = icons.emoji_icon("🙈" if hidden else "👀")
        menu.addAction(
            hidden_icon,
            i18n.tr("tray_show") if hidden else i18n.tr("tray_hide"),
            lambda: self._set_hidden(not hidden),
        )
        menu.addSeparator()
        if self._toggle_chat is not None:
            menu.addAction(icons.emoji_icon("💬"), i18n.tr("tray_chat"), self._toggle_chat)
        muted = self._is_muted()
        sound = QAction(icons.emoji_icon("🔇" if muted else "🔊"), i18n.tr("tray_sound"), menu)
        sound.setCheckable(True)
        sound.setChecked(not muted)
        sound.triggered.connect(lambda on: self._set_muted(not on))
        menu.addAction(sound)
        # 三个能勾、能停的东西挨着「叫声」放：都是「它现在是什么状态」
        if self._toggle_focus is not None:
            focus = QAction(icons.emoji_icon("📖"), i18n.tr("tray_focus"), menu)
            focus.setCheckable(True)
            focus.setChecked(self._focus)
            focus.triggered.connect(lambda on: self._toggle_focus(on))
            menu.addAction(focus)
        if self._toggle_pomodoro is not None:
            active, remaining = self._pomodoro_state()
            pomodoro = QAction(
                icons.emoji_icon("🍅"), pomodoro_text("tray", active, remaining), menu
            )
            pomodoro.triggered.connect(lambda: self._toggle_pomodoro())
            menu.addAction(pomodoro)
        if self._toggle_festivals is not None:
            festivals = QAction(icons.emoji_icon("🎉"), i18n.tr("tray_festivals"), menu)
            festivals.setCheckable(True)
            festivals.setChecked(self._festivals_on())
            festivals.triggered.connect(lambda on: self._toggle_festivals(on))
            menu.addAction(festivals)
        # 桌宠藏着的时候也能喂它一口、看看它的收藏：它不在屏幕上，这些事就从这里走
        feed = feed_menu(
            menu, self._feed_items() if self._feed_items is not None else None, self._feed
        )
        if feed is not None:
            menu.addAction(feed.menuAction())
        menu.addActions(extra_actions(menu, self._extras))
        if self._open_settings is not None:
            menu.addAction(icons.emoji_icon("⚙️"), i18n.tr("tray_settings"), self._open_settings)
        if self._update is not None:
            version, url = self._update
            line = QAction(icons.emoji_icon("🆕"), i18n.tr("tray_update", version=version), menu)
            line.triggered.connect(lambda: open_release_page(url))
            menu.addAction(line)
        menu.addSeparator()
        menu.addAction(icons.emoji_icon("🚪"), i18n.tr("tray_quit"), self._quit_app)
        self._refresh_tooltip()  # 语言换了、或者专注状态变了：提示语别停在旧的上头

    def _on_activated(self, reason) -> None:
        # 三个平台上左键点一下都会走到这里；右键由系统自己弹出菜单
        if reason == QSystemTrayIcon.Trigger:
            self._menu.popup(QCursor.pos())

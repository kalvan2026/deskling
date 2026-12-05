"""托盘图标：给桌宠一个不碍事的总开关。macOS 上在菜单栏右侧，Windows 上在任务栏右下角。

图标就是当前桌宠自己的头像，睡着的时候换成闭眼的，换了角色跟着换。点一下弹出菜单。
"""

from __future__ import annotations

import logging
from typing import Callable, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCursor, QIcon, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from deskling import APP_NAME
from deskling.core import i18n
from deskling.layout import ART_DY, SW
from deskling.ui import icons
from deskling.ui.update import open_release_page

log = logging.getLogger(__name__)

SIZES = (16, 22, 32, 44)  # 逻辑像素。位图本身是 2 倍大小，高分屏上才清楚
SCALE = 2

# 托盘头像取的是造型画布上「脸」的那一块（画面坐标 x, y, 宽, 高，乘 SCALE 是设备像素；
# 渲染时画作整体平移了 layout.ART_DX / ART_DY，这里已经是画布坐标）。
# 新增角色后在这里登记它的脸在哪；没登记的用画布上方居中的一块兜底。
_HEAD_RECTS = {
    "cat": (75, 12, 68, 76),  # 耳朵尖贴着顶边，带一截肩膀
    "duck": (79, 12, 70, 78),  # 嘴要完整：头 + 嘴 + 一截身子
}


def make_icon(
    awake: bool = True, character: Optional[str] = None, variant: Optional[str] = None
) -> QIcon:
    """用当前角色的头像做托盘图标。character 省略时用默认角色。需要在 QApplication 创建之后调用。"""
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
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(SCALE)
        icon.addPixmap(pixmap)
    return icon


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
        parent=None,
    ) -> None:
        self._character = character
        self._variant = variant
        super().__init__(make_icon(True, character, variant), parent)
        self.setToolTip(APP_NAME)
        self._is_hidden = is_hidden
        self._set_hidden = set_hidden
        self._is_muted = is_muted
        self._set_muted = set_muted
        self._toggle_chat = toggle_chat
        self._open_settings = open_settings
        self._quit_app = quit_app
        self._awake = True
        self._update: Optional[Tuple[str, str]] = None  # (版本号, Release 页地址)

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

    def set_update_available(self, version: str, url: str) -> None:
        """记下新版本。菜单是每次弹出时现搭的，下一次打开托盘菜单就会多这一行。"""
        self._update = (version, url)

    def _current_icon(self) -> QIcon:
        return make_icon(self._awake, self._character, self._variant)

    def _rebuild_menu(self) -> None:
        """每次弹出之前现搭一份，所以永远是当前的状态（语言也永远是当前的）。"""
        menu = self._menu
        menu.clear()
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
        if self._open_settings is not None:
            menu.addAction(icons.emoji_icon("⚙️"), i18n.tr("tray_settings"), self._open_settings)
        if self._update is not None:
            version, url = self._update
            line = QAction(icons.emoji_icon("🆕"), i18n.tr("tray_update", version=version), menu)
            line.triggered.connect(lambda: open_release_page(url))
            menu.addAction(line)
        menu.addSeparator()
        menu.addAction(icons.emoji_icon("🚪"), i18n.tr("tray_quit"), self._quit_app)

    def _on_activated(self, reason) -> None:
        # 三个平台上左键点一下都会走到这里；右键由系统自己弹出菜单
        if reason == QSystemTrayIcon.Trigger:
            self._menu.popup(QCursor.pos())

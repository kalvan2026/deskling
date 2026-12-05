"""右键菜单：换角色、换形态、AI 问答、叫声、几个简单指令、退出。

每次右键时现搭一份，所以永远是当前角色的选项。
emoji 一律画成图标放进菜单的图标列（见 ``ui/icons.py``），文字保持干净，
图标列和文字列各归各的，才对得齐。
"""

from typing import Callable, Optional

from PySide6.QtGui import QAction, QActionGroup, QIcon
from PySide6.QtWidgets import QMenu, QWidget

from deskling.characters import registered
from deskling.characters.base import Character
from deskling.core import i18n
from deskling.ui import icons

_SOUND_ICONS = {"on": "🔊", "off": "🔇"}


class PetMenuBuilder:
    """把菜单项接到桌宠上。动作都通过回调发出，菜单本身不认识 sim。"""

    def __init__(
        self,
        *,
        set_character: Callable[[str], None],
        set_variant: Callable[[str], None],
        toggle_chat: Callable[[], None],
        chat_enabled: bool,
        set_muted: Callable[[bool], None],
        speak_random: Callable[[], None],
        sleep: Callable[[], None],
        walk: Callable[[], None],
        dance: Callable[[], None],
        quit_app: Callable[[], None],
        open_settings: Optional[Callable[[], None]] = None,
        copy_reply: Optional[Callable[[], None]] = None,
        show_reply: Optional[Callable[[], None]] = None,
        reply_available: bool = False,
    ) -> None:
        self.set_character = set_character
        self.set_variant = set_variant
        self.toggle_chat = toggle_chat
        self.chat_enabled = chat_enabled
        self.set_muted = set_muted
        self.speak_random = speak_random
        self.sleep = sleep
        self.walk = walk
        self.dance = dance
        self.quit_app = quit_app
        self.open_settings = open_settings
        self.copy_reply = copy_reply
        self.show_reply = show_reply
        self.reply_available = reply_available

    def build(
        self, parent: Optional[QWidget], character: Character, variant: str, muted: bool
    ) -> QMenu:
        menu = QMenu(parent)

        lang = i18n.language()
        role_menu = menu.addMenu(icons.emoji_icon("🐾"), i18n.tr("menu_roles"))
        group = QActionGroup(role_menu)
        for ch in registered():
            act = QAction(ch.display_name(lang), role_menu, checkable=True)
            act.setIcon(icons.emoji_icon(ch.emoji))
            act.setChecked(ch.id == character.id)
            act.triggered.connect(lambda _checked=False, cid=ch.id: self.set_character(cid))
            group.addAction(act)
            role_menu.addAction(act)

        variant_menu = menu.addMenu(icons.emoji_icon("🎭"), i18n.tr("menu_variants"))
        vgroup = QActionGroup(variant_menu)
        for vid in character.variant_ids:
            act = QAction(character.variant(vid).display(lang), variant_menu, checkable=True)
            act.setChecked(vid == variant)
            act.triggered.connect(lambda _checked=False, v=vid: self.set_variant(v))
            vgroup.addAction(act)
            variant_menu.addAction(act)

        if self.chat_enabled:
            menu.addAction(icons.emoji_icon("💬"), i18n.tr("menu_chat"), self.toggle_chat)
        if self.reply_available and self.show_reply is not None:
            # 气泡最多只显示前三行，长回答在这里读全文
            menu.addAction(icons.emoji_icon("📖"), i18n.tr("menu_show_reply"), self.show_reply)
        if self.reply_available and self.copy_reply is not None:
            menu.addAction(icons.emoji_icon("📋"), i18n.tr("menu_copy_reply"), self.copy_reply)
        menu.addSeparator()
        sound_act = QAction(_sound_icon(muted), i18n.tr("menu_sound"), menu, checkable=True)
        sound_act.setChecked(not muted)
        sound_act.triggered.connect(lambda on: self.set_muted(not on))
        menu.addAction(sound_act)
        menu.addAction(icons.emoji_icon("🗣"), i18n.tr("menu_speak"), self.speak_random)
        menu.addAction(icons.emoji_icon("😴"), i18n.tr("menu_sleep"), self.sleep)
        menu.addAction(icons.emoji_icon("🚶"), i18n.tr("menu_walk"), self.walk)
        menu.addAction(icons.emoji_icon("🎵"), i18n.tr("menu_dance"), self.dance)
        if self.open_settings is not None:
            menu.addSeparator()
            menu.addAction(icons.emoji_icon("⚙️"), i18n.tr("tray_settings"), self.open_settings)
        menu.addAction(icons.emoji_icon("🚪"), i18n.tr("tray_quit"), self.quit_app)
        return menu


def _sound_icon(muted: bool) -> QIcon:
    """叫声开关的图标跟着状态走：响着是喇叭，静音是划掉喇叭。"""
    return icons.emoji_icon(_SOUND_ICONS["off" if muted else "on"])

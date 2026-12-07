"""右键菜单：相伴阶段、换角色、换形态、AI 问答、叫声、几个简单指令、退出。

每项都是可选的：回调没传，那一项就不出现。所以只装了一只最朴素的桌宠时，
菜单就是原来的样子；有剧情、有陪伴卡，菜单才多出那几项。

每次右键时现搭一份，所以永远是当前角色的选项。
emoji 一律画成图标放进菜单的图标列（见 ``ui/icons.py``），文字保持干净，
图标列和文字列各归各的，才对得齐。
"""

from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtGui import QAction, QActionGroup, QIcon
from PySide6.QtWidgets import QMenu, QWidget

from deskling.characters import registered
from deskling.characters.base import Character
from deskling.core import i18n
from deskling.ui import icons

_SOUND_ICONS = {"on": "🔊", "off": "🔇"}

# 陪伴卡后面那一组：专注模式、番茄钟、节日模式、年夜饭、小口袋。接了哪个回调就出哪一项
_FOCUS_ICON = "📖"  # 专注时它去角落看书：图标和托盘角标是同一本小书
_POMODORO_ICON = "🍅"
_FESTIVALS_ICON = "🎉"
_FEED_ICON = "🥟"
_POCKET_ICON = "🎒"


def mmss(seconds) -> str:
    """把秒数写成 mm:ss。超过一小时分钟数照实变长（100:05），不折算成小时。"""
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def pomodoro_text(prefix: str, active: bool, remaining: int) -> str:
    """番茄钟那一行的字：没开始是「开始」，进行中是「停止（还剩 mm:ss）」。

    ``prefix`` 是词条的前缀：右键菜单用 "menu"，托盘用 "tray"。
    """
    if not active:
        return i18n.tr(f"{prefix}_pomodoro_start")
    return i18n.tr(f"{prefix}_pomodoro_stop", left=mmss(remaining))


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
        bond_label: str = "",
        come_here: Optional[Callable[[], None]] = None,
        replay_story: Optional[Callable[[str], None]] = None,
        story_beats: Sequence[Tuple[str, str]] = (),
        show_companion_card: Optional[Callable[[], None]] = None,
        toggle_focus: Optional[Callable[[bool], None]] = None,
        is_focus: Optional[Callable[[], bool]] = None,
        toggle_pomodoro: Optional[Callable[[], None]] = None,
        pomodoro_active: Optional[Callable[[], bool]] = None,
        pomodoro_remaining: Optional[Callable[[], int]] = None,
        toggle_festivals: Optional[Callable[[bool], None]] = None,
        festivals_enabled: Optional[Callable[[], bool]] = None,
        pocket_items: Optional[Callable[[], Sequence[Tuple[str, str]]]] = None,
        feed_items: Optional[Callable[[], Sequence[Tuple[str, str]]]] = None,
        feed: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        ``bond_label``     顶上那行不可点的小字（「相伴阶段：眼熟」）
        ``come_here``      「到这块屏幕来」：多显示器用
        ``replay_story``   回看一段看过的剧情，参数是片段 id；``story_beats`` 是 (id, 标题)
        ``show_companion_card`` 打开陪伴卡

        下面几个都靠回调，不传就不出那一项：
        ``toggle_focus``   「专注模式」（可勾选）：``toggle_focus(on)`` 开或关；
                           勾选状态问 ``is_focus()``
        ``toggle_pomodoro``「开始 / 停止番茄钟」：没开始就开始，开始了就停。是不是
                           进行中问 ``pomodoro_active()``，还剩几秒问 ``pomodoro_remaining()``
        ``toggle_festivals``「节日模式」（可勾选）：勾选状态问 ``festivals_enabled()``
        ``pocket_items``   「它的小口袋」子菜单，返回 [(emoji, 名字), ...]；空列表不出子菜单
        ``feed_items``     「喂它吃年夜饭」子菜单，返回 [(吃的 id, 名字), ...]。和 ``feed`` 两个
                           都接了才出；不在饭点列表是空的，就不出。点哪一样就 ``feed(id)``
        """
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
        self.bond_label = bond_label
        self.come_here = come_here
        self.replay_story = replay_story
        self.story_beats = tuple(story_beats)
        self.show_companion_card = show_companion_card
        self.toggle_focus = toggle_focus
        self.is_focus = is_focus
        self.toggle_pomodoro = toggle_pomodoro
        self.pomodoro_active = pomodoro_active
        self.pomodoro_remaining = pomodoro_remaining
        self.toggle_festivals = toggle_festivals
        self.festivals_enabled = festivals_enabled
        self.pocket_items = pocket_items
        self.feed_items = feed_items
        self.feed = feed

    def build(
        self, parent: Optional[QWidget], character: Character, variant: str, muted: bool
    ) -> QMenu:
        menu = QMenu(parent)

        if self.bond_label:
            # 不显示数字和进度条：想知道的人，在这一行小字里看得到阶段就够了
            bond_act = QAction(self.bond_label, menu)
            bond_act.setEnabled(False)
            menu.addAction(bond_act)
            menu.addSeparator()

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
        if self.come_here is not None:
            menu.addAction(icons.emoji_icon("🖥"), i18n.tr("menu_come_screen"), self.come_here)
        if self.replay_story is not None and self.story_beats:
            replay = menu.addMenu(icons.emoji_icon("📖"), i18n.tr("menu_replay_story"))
            for beat_id, title in self.story_beats:
                replay.addAction(title, lambda bid=beat_id: self.replay_story(bid))
        if self.show_companion_card is not None:
            menu.addAction(
                icons.emoji_icon("🗓"), i18n.tr("menu_companion_card"), self.show_companion_card
            )
        extras = self._extras(menu)
        if extras:
            # 陪伴卡下面隔一道细线：上面是逗它，这里是一组模式和工具
            menu.addSeparator()
            menu.addActions(extras)
        if self.open_settings is not None:
            menu.addSeparator()
            menu.addAction(icons.emoji_icon("⚙️"), i18n.tr("tray_settings"), self.open_settings)
        menu.addAction(icons.emoji_icon("🚪"), i18n.tr("tray_quit"), self.quit_app)
        return menu

    def _extras(self, menu: QMenu) -> List[QAction]:
        """专注模式、番茄钟、节日模式、年夜饭、小口袋。哪一项的回调没接，哪一项就不出。"""
        acts: List[QAction] = []
        if self.toggle_focus is not None:
            focus = QAction(icons.emoji_icon(_FOCUS_ICON), i18n.tr("menu_focus"), menu)
            focus.setCheckable(True)
            focus.setChecked(bool(self.is_focus()) if self.is_focus is not None else False)
            focus.triggered.connect(lambda on: self.toggle_focus(on))
            acts.append(focus)
        if self.toggle_pomodoro is not None:
            active = bool(self.pomodoro_active()) if self.pomodoro_active is not None else False
            remaining = self._remaining(active)
            pomodoro = QAction(
                icons.emoji_icon(_POMODORO_ICON), pomodoro_text("menu", active, remaining), menu
            )
            pomodoro.triggered.connect(lambda: self.toggle_pomodoro())
            acts.append(pomodoro)
        if self.toggle_festivals is not None:
            festivals = QAction(icons.emoji_icon(_FESTIVALS_ICON), i18n.tr("menu_festivals"), menu)
            festivals.setCheckable(True)
            festivals.setChecked(
                bool(self.festivals_enabled()) if self.festivals_enabled is not None else False
            )
            festivals.triggered.connect(lambda on: self.toggle_festivals(on))
            acts.append(festivals)
        dinner = self._feed(menu)
        if dinner is not None:
            acts.append(dinner.menuAction())
        pocket = self._pocket(menu)
        if pocket is not None:
            acts.append(pocket.menuAction())
        return acts

    def _remaining(self, active: bool) -> int:
        """番茄钟还剩几秒。没在进行，或者没人能回答，就是 0。"""
        if not active or self.pomodoro_remaining is None:
            return 0
        return max(0, int(self.pomodoro_remaining()))

    def _feed(self, menu: QMenu) -> Optional[QMenu]:
        """「喂它吃年夜饭」：此刻能喂的每一样，点一下就喂一口。

        只在饭点有（过年那几天），别的日子列表是空的，这一项就不出。
        """
        if self.feed_items is None or self.feed is None:
            return None
        foods = list(self.feed_items() or [])
        if not foods:
            return None
        feed = self.feed
        dinner = menu.addMenu(icons.emoji_icon(_FEED_ICON), i18n.tr("menu_feed"))
        for food_id, label in foods:
            dinner.addAction(label, lambda fid=food_id: feed(fid))
        return dinner

    def _pocket(self, menu: QMenu) -> Optional[QMenu]:
        """「它的小口袋」：把它攒下的小东西列出来，只是看看，不能点。"""
        if self.pocket_items is None:
            return None
        items = list(self.pocket_items() or [])
        if not items:
            return None
        pocket = menu.addMenu(icons.emoji_icon(_POCKET_ICON), i18n.tr("menu_pocket"))
        for emoji, label in items:
            act = QAction(label, pocket)
            act.setIcon(icons.emoji_icon(emoji))
            act.setEnabled(False)
            pocket.addAction(act)
        return pocket


def _sound_icon(muted: bool) -> QIcon:
    """叫声开关的图标跟着状态走：响着是喇叭，静音是划掉喇叭。"""
    return icons.emoji_icon(_SOUND_ICONS["off" if muted else "on"])

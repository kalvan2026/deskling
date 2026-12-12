"""右键菜单：相伴阶段、换角色、换形态、改名字、AI 问答、叫声、几个简单指令、退出。

每项都是可选的：回调没传，那一项就不出现。所以只装了一只最朴素的桌宠时，
菜单就是原来的样子；有剧情、有陪伴卡，菜单才多出那几项。

每次右键时现搭一份，所以永远是当前角色的选项。
emoji 一律画成图标放进菜单的图标列（见 ``ui/icons.py``），文字保持干净，
图标列和文字列各归各的，才对得齐。
"""

from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtGui import QAction, QActionGroup, QIcon, QScreen
from PySide6.QtWidgets import QMenu, QWidget

from deskling.characters import registered
from deskling.characters.base import Character
from deskling.core import i18n
from deskling.ui import icons
from deskling.ui import screens as screen_tools

_SOUND_ICONS = {"on": "🔊", "off": "🔇"}

# 陪伴卡后面那一组：专注模式、番茄钟、节日模式、喂它吃点东西、此刻才有的几样、小口袋。
# 接了哪个回调就出哪一项
_FOCUS_ICON = "📖"  # 专注时它去角落看书：图标和托盘角标是同一本小书
_POMODORO_ICON = "🍅"
_FESTIVALS_ICON = "🎉"
_FEED_ICON = "🥟"
_FEED_FALLBACK_ICON = "🍽️"  # 吃的没带图标时，摆在它前面的那个小盘子
_POCKET_ICON = "🎒"
_WARDROBE_ICON = "🎩"  # 给它打扮：衣柜
_ALBUM_ICON = "📷"  # 回忆相册：你们一起经过的事
_ACHIEVEMENT_ICON = "🏅"  # 小徽章：得了才知道的成就页
_PORTRAIT_ICON = "🪞"  # 它眼里的你：半年攒下的相处摆成一张画像
_HOME_ICON = "🏠"  # 小窝：有没有、放哪儿、暂时收起来
_RENAME_ICON = "✏️"  # 改名字

ExtraItem = Tuple[str, str, Callable[[], None]]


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


def feed_menu(
    parent: QMenu,
    items: Optional[Sequence[Sequence[str]]],
    feed: Optional[Callable[..., None]],
) -> Optional[QMenu]:
    """「喂它吃点东西」的子菜单：此刻能喂的每一样，点一下就喂一口。右键菜单和托盘共用。

    ``items`` 是 [(吃的 id, 名字), ...]，第三项可以是图标（飞过去的就是它）。
    点哪一样就 ``feed(id)``；带了图标的，是 ``feed(id, 图标)``。
    列表是空的、或者没接 ``feed``，就不出这一项。
    """
    foods = [tuple(item) for item in (items or ()) if item and len(item) >= 2]
    if feed is None or not foods:
        return None
    menu = parent.addMenu(icons.emoji_icon(_FEED_ICON), i18n.tr("menu_feed"))
    for item in foods:
        food_id, label = str(item[0]), str(item[1])
        emoji = str(item[2]).strip() if len(item) > 2 and item[2] else ""
        act = QAction(label, menu)
        act.setIcon(icons.emoji_icon(emoji or _FEED_FALLBACK_ICON))
        act.triggered.connect(
            lambda _checked=False, fid=food_id, emo=emoji: feed(fid, emo) if emo else feed(fid)
        )
        menu.addAction(act)
    return menu


def extra_actions(
    menu: QMenu, extra_items: Optional[Callable[[], Sequence[ExtraItem]]]
) -> List[QAction]:
    """「此刻才有的几样」：``extra_items()`` 现给 [(图标, 文字, 点下去做的事), ...]。

    过年那几天才有的猜灯谜、收过心意卡的那天才有的回看，都走这里。
    没接、或者给的是空列表，就什么都不出。
    """
    acts: List[QAction] = []
    for emoji, text, run in (extra_items() if extra_items is not None else ()) or ():
        act = QAction(icons.emoji_icon(emoji), text, menu)
        act.triggered.connect(lambda _checked=False, fn=run: fn())
        acts.append(act)
    return acts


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
        go_to_screen: Optional[Callable[[QScreen], None]] = None,
        replay_story: Optional[Callable[[str], None]] = None,
        story_beats: Sequence[Tuple[str, str]] = (),
        show_companion_card: Optional[Callable[[], None]] = None,
        open_wardrobe: Optional[Callable[[], None]] = None,
        show_album: Optional[Callable[[], None]] = None,
        show_achievements: Optional[Callable[[], None]] = None,
        show_portrait: Optional[Callable[[], None]] = None,
        rename_pet: Optional[Callable[[], None]] = None,
        toggle_focus: Optional[Callable[[bool], None]] = None,
        is_focus: Optional[Callable[[], bool]] = None,
        toggle_pomodoro: Optional[Callable[[], None]] = None,
        pomodoro_active: Optional[Callable[[], bool]] = None,
        pomodoro_remaining: Optional[Callable[[], int]] = None,
        toggle_festivals: Optional[Callable[[bool], None]] = None,
        festivals_enabled: Optional[Callable[[], bool]] = None,
        pocket_items: Optional[Callable[[], Sequence[Tuple[str, str]]]] = None,
        feed_items: Optional[Callable[[], Sequence[Sequence[str]]]] = None,
        feed: Optional[Callable[..., None]] = None,
        extra_items: Optional[Callable[[], Sequence[ExtraItem]]] = None,
        home_menu: Optional[Callable[[QMenu], None]] = None,
    ) -> None:
        """
        ``bond_label``     顶上那行不可点的小字（「相伴阶段：眼熟」）
        ``come_here``      「到这块屏幕来」：把它叫到鼠标所在的那块屏、鼠标的正下方
        ``go_to_screen``   接了两块以上屏幕时，「到这块屏幕来」是个子菜单，每块屏各一项，
                           点哪块是 ``go_to_screen(那块屏幕)``。没传的话不管几块屏都是
                           普通的一项，走 ``come_here``
        ``replay_story``   回看一段看过的剧情，参数是片段 id；``story_beats`` 是 (id, 标题)
        ``show_companion_card`` 打开陪伴卡
        ``open_wardrobe``    「给它打扮」：打开衣柜；不传就不出这一项
        ``show_album``       「回忆相册」：打开相册的小窗；不传就不出这一项
        ``show_achievements``「小徽章」：打开成就页；不传就不出这一项
        ``show_portrait``    「它眼里的你」：打开画像的小窗；不传就不出这一项
        ``rename_pet``       「改名字…」：打开改名的小窗；不传就不出这一项

        下面几个都靠回调，不传就不出那一项：
        ``toggle_focus``   「专注模式」（可勾选）：``toggle_focus(on)`` 开或关；
                           勾选状态问 ``is_focus()``
        ``toggle_pomodoro``「开始 / 停止番茄钟」：没开始就开始，开始了就停。是不是
                           进行中问 ``pomodoro_active()``，还剩几秒问 ``pomodoro_remaining()``
        ``toggle_festivals``「节日模式」（可勾选）：勾选状态问 ``festivals_enabled()``
        ``pocket_items``   「它的小口袋」子菜单，返回 [(emoji, 名字), ...]；空列表不出子菜单
        ``feed_items``     「喂它吃点东西」子菜单，返回 [(吃的 id, 名字, 图标), ...]。和 ``feed``
                           两个都接了才出；列表是空的就不出。点哪一样就 ``feed(id, 图标)``，
                           没带图标的吃的是 ``feed(id)``（见 ``feed_menu``）
        ``extra_items``    此刻才有的几样，返回 [(图标, 文字, 点下去做的事), ...]；排在小口袋前面
        ``home_menu``      「小窝」子菜单：``home_menu(子菜单)`` 往里填小窝的那几项（见
                           ``ui/home.py`` 的 ``fill_home_menu``）；不传就不出这一项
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
        self.go_to_screen = go_to_screen
        self.replay_story = replay_story
        self.story_beats = tuple(story_beats)
        self.show_companion_card = show_companion_card
        self.open_wardrobe = open_wardrobe
        self.show_album = show_album
        self.show_achievements = show_achievements
        self.show_portrait = show_portrait
        self.rename_pet = rename_pet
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
        self.extra_items = extra_items
        self.home_menu = home_menu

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
        # 幼年版不进菜单：它只在儿童节替一天，不能被挑来长期当角色
        for ch in registered():
            if ch.kid_of:
                continue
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

        if self.rename_pet is not None:
            menu.addAction(icons.emoji_icon(_RENAME_ICON), i18n.tr("menu_rename"), self.rename_pet)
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
            found = screen_tools.screens()
            if self.go_to_screen is not None and len(found) > 1:
                # 点菜单项的时候鼠标只能在本屏，「去鼠标那块屏」是点不到的：要点名去哪一块。
                # 每次右键现搭，拔了显示器再右键，列出来的就是现在的
                go = self.go_to_screen
                come = menu.addMenu(icons.emoji_icon("🖥"), i18n.tr("menu_come_screen"))
                for index, screen in enumerate(found, 1):
                    come.addAction(
                        icons.emoji_icon("🖥"),
                        screen_tools.screen_label(screen, index),
                        lambda _checked=False, target=screen: go(target),
                    )
            else:
                menu.addAction(icons.emoji_icon("🖥"), i18n.tr("menu_come_screen"), self.come_here)
        if self.replay_story is not None and self.story_beats:
            replay = menu.addMenu(icons.emoji_icon("📖"), i18n.tr("menu_replay_story"))
            for beat_id, title in self.story_beats:
                replay.addAction(title, lambda bid=beat_id: self.replay_story(bid))
        if self.show_companion_card is not None:
            menu.addAction(
                icons.emoji_icon("🗓"), i18n.tr("menu_companion_card"), self.show_companion_card
            )
        if self.open_wardrobe is not None:
            menu.addAction(
                icons.emoji_icon(_WARDROBE_ICON), i18n.tr("menu_wardrobe"), self.open_wardrobe
            )
        if self.show_album is not None:
            menu.addAction(icons.emoji_icon(_ALBUM_ICON), i18n.tr("menu_album"), self.show_album)
        if self.show_achievements is not None:
            menu.addAction(
                icons.emoji_icon(_ACHIEVEMENT_ICON),
                i18n.tr("menu_achievements"),
                self.show_achievements,
            )
        if self.show_portrait is not None:
            menu.addAction(
                icons.emoji_icon(_PORTRAIT_ICON), i18n.tr("menu_portrait"), self.show_portrait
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
        """专注模式、番茄钟、节日模式、喂它吃点东西、此刻才有的几样、小口袋、小窝。
        哪一项的回调没接，哪一项就不出。"""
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
        acts.extend(extra_actions(menu, self.extra_items))
        pocket = self._pocket(menu)
        if pocket is not None:
            acts.append(pocket.menuAction())
        if self.home_menu is not None:
            nest = menu.addMenu(icons.emoji_icon(_HOME_ICON), i18n.tr("menu_home"))
            self.home_menu(nest)
            acts.append(nest.menuAction())
        return acts

    def _remaining(self, active: bool) -> int:
        """番茄钟还剩几秒。没在进行，或者没人能回答，就是 0。"""
        if not active or self.pomodoro_remaining is None:
            return 0
        return max(0, int(self.pomodoro_remaining()))

    def _feed(self, menu: QMenu) -> Optional[QMenu]:
        """「喂它吃点东西」：此刻能喂的每一样，点一下就喂一口（搭法见 ``feed_menu``）。"""
        if self.feed_items is None:
            return None
        return feed_menu(menu, self.feed_items(), self.feed)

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

"""进程入口：解析参数、准备主目录和日志、保证单实例，然后把各层装配起来。

    python -m deskling                     启动桌宠
    python -m deskling --preview [图]      渲染全部动画帧到对照图后退出
    python -m deskling --check             输出环境诊断后退出（报 bug 时附上）
    python -m deskling --home 路径         指定主目录（便携 / 多开 / 测试）

需要 Qt 的导入都放在函数里面，这样 --version 和 --check 不用先起 QApplication。
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import platform as _system
import random
import shutil
import sys
import time
from dataclasses import is_dataclass, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from deskling import APP_NAME, VERSION
from deskling import platform as pet_platform
from deskling.characters.accessories import dress
from deskling.core import events, i18n, logging_setup, paths, update
from deskling.core.config import AppConfig, load_config, write_config
from deskling.layout import FEET_IN_WINDOW, PAD, SW
from deskling.plugins.weather import accessories_for

log = logging.getLogger(__name__)

DEFAULT_PREVIEW = "build/preview.png"
CHECK_REPORT = "check-report.txt"  # 打包版跑 --check 时，诊断报告写在这里
ARRIVAL_STORY_DELAY_SEC = 3.0  # 走进来站定之后，隔这么久再开讲开场的剧情（先喘口气）
DREAM_MIN_BOND = 2  # 眼熟之后睡着才会做梦：刚认识的那几天，还不到有什么可梦的时候
HOTKEY_PAT_SPOT = (PAD + SW // 2, FEET_IN_WINDOW - 60)  # 快捷键「摸一下」落在身子中间（窗口坐标）

# 此刻才有的几样：点下去做什么，菜单里用什么图标
RIDDLE_ICON = "🏮"
COLLECTION_ICON = "📗"
NOTE_CARD_ICON = "💌"
FESTIVAL_FOOD_ICONS = {"fish": "🐟", "tangyuan": "🍡", "dumpling": "🥟"}
BIRD_FEET = ("duck", "penguin")  # 心意卡左下角的脚印：这两只是三根脚趾


# ---------------------------------------------------------------- 命令行
def _parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="deskling", description=APP_NAME)
    parser.add_argument(
        "--preview",
        nargs="?",
        const=DEFAULT_PREVIEW,
        metavar="PATH",
        help=f"渲染全部动画帧到对照图后退出（默认 {DEFAULT_PREVIEW}）",
    )
    parser.add_argument("--check", action="store_true", help="输出环境诊断后退出")
    parser.add_argument(
        "--home",
        metavar="DIR",
        help=f"应用主目录（也可以用环境变量 {paths.ENV_HOME}）",
    )
    parser.add_argument("--character", metavar="ID", help="启动时用的角色（默认读存档）")
    parser.add_argument("--debug", action="store_true", help="输出详细日志")
    parser.add_argument(
        "--smoke-test",
        metavar="MS",
        type=int,
        help="启动后自动做一串互动并在 MS 毫秒后退出；出错返回 1（CI 验证打包产物用）",
    )
    parser.add_argument("--version", "-V", action="version", version=f"{APP_NAME} {VERSION}")
    return parser.parse_args(argv)


def prepare_home(home: Path) -> None:
    """建主目录，把旧版目录里的配置和存档拷过来。"""
    home.mkdir(parents=True, exist_ok=True)
    moved = paths.migrate_legacy_files(home)
    if moved:
        log.info("已从 %s 迁移: %s", paths.legacy_home(), "、".join(moved))


def run_check(home: Path, config: AppConfig) -> int:
    """输出诊断信息。

    打包后的程序没有控制台，print 出来没人看得见，所以那种情况下把报告写成
    文件（主目录下的 check-report.txt）再用系统默认程序打开。
    """
    report = describe(home, config)
    if paths.is_frozen():
        target = home / CHECK_REPORT
        try:
            target.write_text(report + "\n", encoding="utf-8")
        except OSError:
            log.exception("诊断报告写不进去: %s", target)
            return 1
        pet_platform.open_file(target)
        return 0
    print(report)
    return 0


# ---------------------------------------------------------------- --check
def _mask(secret: str) -> str:
    return ("*" * 4 + secret[-4:]) if len(secret) >= 8 else "****"


def _hotkey_summary(hotkeys) -> str:
    """诊断报告里全局快捷键那一项。组合键本身不是隐私，照实写出来，报问题时用得上。

    动作名和设置窗口「快捷键」页上的标签是同一份（有测试对着翻译表核对）：
    报告贴进 issue 之后，读的人能在自己的设置里找到是哪一栏。
    """
    if not hotkeys.enabled:
        return "关"
    parts = []
    for label, text in (
        ("叫它过来", hotkeys.come),
        ("摸一下", hotkeys.pat),
        ("和它聊天", hotkeys.chat),
    ):
        if str(text or "").strip():
            parts.append(f"{label} {str(text).strip()}")
    return "开（{}）".format("，".join(parts)) if parts else "开（还没写组合键）"


def describe(home: Path, config: AppConfig) -> str:
    """给 --check 用的环境信息。纯文本，可以整段贴进 bug 报告。"""
    from deskling import packs
    from deskling.audio import SoundPlayer
    from deskling.characters import registered
    from deskling.state import StateStore

    pack_issues = packs.apply(home, config.packs.enabled)  # 纯内存操作，只为把包角色认出来
    lines = [
        f"{APP_NAME} {VERSION}",
        "系统: {} {} ({})  Python {}{}".format(
            _system.system(),
            _system.release(),
            _system.machine(),
            _system.python_version(),
            "  [打包版]" if paths.is_frozen() else "",
        ),
        f"主目录: {home}",
    ]
    loaded = packs.loaded()
    if loaded:
        lines.append(
            "资源包: {}（{}）".format(
                len(loaded),
                "、".join(p.display() for p in loaded),
            )
        )
    else:
        lines.append("资源包: 没有（有的话放进主目录的 packs 文件夹，再到设置里启用）")
    for issue in pack_issues:
        lines.append(f"  ⚠ {issue}")
    config_file = home / paths.CONFIG_FILE
    if config_file.is_file():
        note = ("  ⚠ " + "；".join(config.warnings)) if config.warnings else ""
        lines.append(f"配置: {config_file}{note}")
    else:
        lines.append("配置: 没有 config.json，全部使用默认值（示例见 config.example.json）")
    ai = config.ai
    if ai.configured:
        lines.append(f"AI: 已配置  模型={ai.model}  接口={ai.api_base}  Key={_mask(ai.api_key)}")
    else:
        lines.append("AI: 未配置（对话和每日台词不可用，其它功能正常）")
    lines.append(
        f"作息: 小憩 {config.sleep.auto_min:.0f}~{config.sleep.auto_max:.0f} 秒；键鼠空闲 {config.sleep.idle_sleep_sec:.0f} 秒后自动睡（0 = 关闭）"
    )
    lines.append(
        f"行为: 发呆后睡着的概率 {config.behavior.nap_chance:.2f}；随机叫声最小间隔 {config.behavior.random_call_interval:.0f} 秒"
    )

    # 配置里写着打开的集成。名字列在这儿，跑得怎么样看日志：哪个装不上、哪个出错了，
    # 日志里都有「集成」开头的一行
    lines.append(
        "集成: " + ("、".join(config.plugins.enabled) if config.plugins.enabled else "都没开")
    )
    state_file = home / paths.STATE_FILE
    if state_file.is_file():
        state = StateStore(state_file).load()
        lines.append(
            "存档: {}（角色 {} / {}，静音 {}，领养于 {}）".format(
                state_file,
                state.character,
                state.variant,
                state.muted,
                state.adopted_at or "未知",
            )
        )
        memories = state.memory.get("items") if isinstance(state.memory, dict) else None
        seen = state.story.get("seen") if isinstance(state.story, dict) else None
        count = len(memories) if isinstance(memories, list) else 0
        watched = len(seen) if isinstance(seen, list) else 0
        lines.append(f"陪伴: 记忆 {count} 条（只存本地，内容不写在这里）；看过的剧情 {watched} 段")
    else:
        lines.append("存档: 还没有（第一次运行时创建）")
    lines.append(
        "设置: 节日模式 {}；自动专注 {}；记忆 {}；音量 {:.0%}；番茄钟 {} 分钟 + 休息 {} 分钟；免打扰 {}~{}".format(
            "开" if config.behavior.festivals_enabled else "关",
            "开" if config.behavior.focus_mode else "关",
            "开" if config.behavior.memory_enabled else "关",
            config.sound.volume,
            config.pomodoro.work_min,
            config.pomodoro.break_min,
            config.behavior.quiet_hours_start or "没设",
            config.behavior.quiet_hours_end or "没设",
        )
    )

    player = SoundPlayer(
        home / "sounds",
        paths.resource("sounds"),
        home / paths.CACHE_DIR / "sounds",
        pack_dirs=packs.sound_dirs(),
    )
    lines.append(
        "界面: 语言 {}；字号 {}；高对比 {}；全局快捷键 {}".format(
            i18n.language(),
            {"s": "小", "m": "中", "l": "大"}.get(config.ui.text_size, config.ui.text_size),
            "开" if config.ui.high_contrast else "关",
            _hotkey_summary(config.hotkeys),
        )
    )
    lines.append(
        "叫声: "
        + "；".join("{}={}".format(ch.id, player.source_for(ch.id) or "无") for ch in registered())
    )
    lines.append(
        "角色: "
        + "，".join("{}({})".format(ch.id, "/".join(ch.variant_ids)) for ch in registered())
    )
    lines.append(
        f"平台后端: {pet_platform.platform_name()}  当前键鼠空闲 {pet_platform.idle_seconds():.1f} 秒"
    )
    if pet_platform.autostart_supported():
        lines.append("开机自启: " + ("已打开" if pet_platform.autostart_enabled() else "未打开"))
    else:
        lines.append("开机自启: 这种运行方式下设置不了")
    lines.append("日志: %s" % (home / paths.LOGS_DIR / (paths.APP_ID + ".log")))
    return "\n".join(lines)


# ---------------------------------------------------------------- --preview
def run_preview(out: str) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from deskling import packs
    from deskling.render.sheet import render_sheet

    app = QApplication.instance() or QApplication([])
    packs.load_builtin()  # 对照图里有随程序发布的角色；用户自己的包不在内
    path = Path(out).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    if not render_sheet().save(str(path)):
        print("保存失败:", path, file=sys.stderr)
        return 1
    print("preview ->", path)
    _ = app
    return 0


# ---------------------------------------------------------------- 桌宠
class SingleInstance:
    """同一主目录只允许一个桌宠在跑，再启动一个会立即退出。

    用锁文件而不是固定端口：不同主目录互不影响，所以开发版和正式版
    可以用不同的 --home 同时运行。
    """

    def __init__(self, path: Path) -> None:
        from PySide6.QtCore import QLockFile

        self._lock = QLockFile(str(path))

    def acquire(self) -> bool:
        return self._lock.tryLock(0)

    def release(self) -> None:
        self._lock.unlock()


class PetApp:
    """装配好的桌宠应用：存档 → sim → 窗口 → 各服务，互相接好线。"""

    hotkey_backend = None  # 测试里换成假的：测试不去占这台机器上的全局快捷键

    def __init__(
        self,
        home: Path,
        config: AppConfig,
        character: Optional[str] = None,
        silent: bool = False,
    ) -> None:
        from PySide6.QtCore import QRect
        from PySide6.QtWidgets import QApplication

        from deskling import state as state_store
        from deskling.ai.chat import Conversation
        from deskling.ai.daily_lines import DailyLinesService
        from deskling.ai.history import ChatHistory
        from deskling.audio import SoundPlayer, VoiceOver
        from deskling.behavior.festivals import FestivalEngine
        from deskling.behavior.foods import food_book
        from deskling.behavior.idle_actions import IdleActionScheduler
        from deskling.behavior.lines import LineBook
        from deskling.behavior.signals import OwnerSignals, WorldSignals
        from deskling.behavior.sim import Bounds, PetSim
        from deskling.behavior.story import StoryPlayer, load_stories
        from deskling.plugins import PluginHost
        from deskling.ui import fonts
        from deskling.ui.fullscreen_watch import FullscreenWatch
        from deskling.ui.hotkeys import HotkeyManager
        from deskling.ui.pet_window import PetWindow
        from deskling.ui.screen_watch import ScreenWatch
        from deskling.ui.upkeep import Upkeep

        self.app = QApplication.instance() or QApplication([])  # 测试里复用已有的
        self.app.setApplicationName(APP_NAME)
        self.app.setApplicationVersion(VERSION)
        # 退出只走右键菜单和托盘里的「退出」。不靠「最后一个窗口关闭就退出」：
        # 桌宠可以被先藏起来，这时关掉设置窗口并不该让应用跟着消失。
        self.app.setQuitOnLastWindowClosed(False)

        self.home = Path(home)
        self.config = config
        i18n.set_language(config.ui.language)  # 界面语言在搭任何窗口之前定好
        fonts.set_text_size(config.ui.text_size)  # 界面字号也是：窗口的大小跟着它走
        from deskling import packs

        # 资源包要在存档读出来之前装好，存档里的包角色才被认得。坏包在这里
        # 只会留下一行日志，不影响启动。
        packs.apply(self.home, self.config.packs.enabled)
        from deskling.state import backup as backup_tools

        store = state_store.StateStore(home / paths.STATE_FILE)
        self.store = store
        # 上次退出前排下的导入（设置里「从备份导入」）：先落到存档文件上，这次启动读到的就是它
        pending = backup_tools.take_pending_import(home)
        if pending is not None and not store.restore(pending):
            log.warning("排队的导入没落到存档上，还用原来的存档")
        # 网盘文件夹同步：设置里开了、选了文件夹，开机先跟那边对一遍（谁新用谁），
        # 读到的就是对的那只。办不成只记日志，不挡启动。
        from deskling.state.sync import StateSync

        self.sync = StateSync(home)
        self.sync.configure(config.sync.enabled, config.sync.folder)
        action = self.sync.reconcile()
        if action:
            log.info("存档同步：%s", action)
        self.state = state = store.load()
        if character:
            state.character = character
        first_run = not store.exists()
        if not first_run:
            # 大版本升上去之前，把旧版写下的存档先自动备份一份。
            # 要在任何一次保存之前做：拿到的才是旧版留下的原样
            backup_tools.maybe_autobackup(store.path, state.app_version, VERSION)
        state.app_version = VERSION
        if first_run:
            # 头一回见面：它走进来站定以后，旁边开那场小小的领养（领养、改名那几个方法在下面）
            state.introduced = False
        if first_run or not state.adopted_at:
            # 记下领养时间。从旧版迁移来的存档没有这个字段，用文件创建时间估计
            store.save(state, adopted=state_store.file_time(store.path))

        linebook = LineBook(home / paths.LINES_DIR)
        self.bus = events.EventBus()
        self.festivals = FestivalEngine(enabled=config.behavior.festivals_enabled, home=self.home)
        self.festivals.load_dict(state.festivals)  # 攒到的年货、说过的拜年……接着上次来
        self.signals = OwnerSignals(away_sec=config.sleep.idle_sleep_sec or 300.0)
        # 外面的事实（在放音乐、外面在下雨）：你亲手打开的集成放进来，sim 只管问一句
        self.world = WorldSignals()
        story_player = StoryPlayer(load_stories(lang=i18n.language()), progress=state.story)
        self.sim = PetSim(
            state.character,
            state.variant,
            state.muted,
            config=config,
            linebook=linebook,
            bus=self.bus,
            bond=state.bond,
            mood=state.mood,
            stats=state.stats,
            story=story_player,
            reduced_motion=pet_platform.reduce_motion_enabled(),
            respond=state.respond,  # 今天说过哪些话：重启之后也不重复
            memory=state.memory,
            festivals=self.festivals,
            world=self.world,
            personality=state.personality,  # 它最近是什么脾气：接着上次来
            collection=state.collection,  # 叼回来的小东西
            foods=food_book(home),  # 平时能喂它的那几样（foods.json）
            outfit=state.outfit,  # 你在衣柜里给它挑的那一身
            wardrobe=state.wardrobe,  # 到过手的配饰，相处记录清掉以后也还在
            achievements=state.achievements,  # 到了手的小徽章，接着上次来
        )
        self.sim.adopted_at = state.adopted_at
        # 叫它过来的时候看一眼鼠标在哪：只在你喊它的那一刻读一次，不记录轨迹
        self.sim.set_cursor_provider(self._cursor_pos)
        # 集成（连上你正在用的东西）：默认一个都没开。开着的各跑在自己的线程里，
        # 出什么事都只到它自己为止；它们递来的东西每一拍由 upkeep 送到主线程上
        self.plugins = PluginHost(
            bus=self.bus,
            world=self.world,
            enabled=config.plugins.enabled,
            settings=config.plugins.settings,
        )
        player = SoundPlayer(
            home / "sounds",
            paths.resource("sounds"),
            home / paths.CACHE_DIR / "sounds",
            play=(lambda path, volume=1.0: True) if silent else None,
            loop=(lambda path, volume=1.0: True) if silent else None,
            stop=(lambda: None) if silent else None,
            pack_dirs=packs.sound_dirs(),
        )  # 冒烟模式不出声
        player.volume = config.sound.volume
        self.player = player
        # 把它的话读出来（可选，默认关）：只在本地合成，读放在它自己的线程里
        self.voice = VoiceOver(
            speak=(lambda *a, **k: True) if silent else None,
            work_dir=home / paths.CACHE_DIR / "tts",
        )
        self.voice.enabled = config.sound.voice
        # 对话记录存在本地主目录里，换一句话的上下文时只带最近三天（见 docs/PRIVACY.md）
        self.chat_store = ChatHistory(home / paths.CHAT_HISTORY_FILE)
        self.conversation = Conversation(
            config,
            role_name=self._ai_role,  # 你给它起了名，AI 那边也按这个名字认它
            persona=lambda: self.sim.character.persona,
            context=self._chat_context,
            store=self.chat_store,
            character=state.character,
        )
        self.conversation.on_ask = self._on_ask  # 你说的每一句话，它先看看有没有值得记的
        self.daily_lines = DailyLinesService(home, config)
        # 做梦时掷骰子用的一股随机数，和应用里别的随机数分开：梦多一点少一点，
        # 不会带着它走路、发呆那一路跟着变
        self._dream_rng = random.Random(0xD4EA)
        upkeep = Upkeep(
            self.sim,
            linebook,
            self.daily_lines,
            persist=self._persist,
            signals=self.signals,
            idle_fn=pet_platform.idle_seconds,
            bus=self.bus,
            festivals=self.festivals,
            on_new_year_card=self.show_companion_card,
            pump=self.plugins.pump,  # 集成递来的事实和时刻，在界面线程上落地
            on_note_card=self._hand_note_card,  # 情人节的心意卡：开着不重启也递得到
            on_motion_pref=lambda: (
                self.window.refresh_motion_pref()
            ),  # 系统的「减弱动态效果」改了就跟上
        )

        self._watch = watch = ScreenWatch(self._screen_is_off)  # 锁屏、息屏的时候停下来
        # 全屏应用看着（游戏、放映、全屏开会）：答案放进 sim，开会免打扰用。
        # 只有日历伴侣和「全屏时快捷键不触发」用得到（_sync_fullscreen_watch）：都没开
        # 就不去问前台——那一问在 macOS 上要辅助功能的授权，不该为没人用的功能弹窗
        self._fullscreen_watch = FullscreenWatch(pet_platform.fullscreen_app)
        from deskling.ui.home import HomeWindow

        # 小窝：屏幕角上的垫子、食盆和玩具。默认没有，从右键菜单里「把小窝摆出来」
        self.pet_home = HomeWindow(
            is_clear=self._home_is_clear,
            on_play=self._play_with_toy,
            menu_actions=self._home_actions,
            feed_items=self.feed_items,
            feed=self.feed,
        )
        self.window = PetWindow(
            self.sim,
            player,
            idle_fn=pet_platform.idle_seconds,
            persist=self._persist,
            conversation=self.conversation,
            upkeep=upkeep,
            open_settings=self.open_settings,
            idle_actions=IdleActionScheduler(),
            accessory_for=self._worn,
            effect_for=lambda: self._effects(time.time()),
            actions_for=lambda: (
                *self.festivals.idle_actions(time.time()),
                *self.world.music_actions(),  # 你在放音乐：发呆时它跟着点点头
            ),
            show_companion_card=self.show_companion_card,
            bus=self.bus,
            menu_hooks=self._menu_hooks,
            watch=watch,
            fullscreen=lambda: self._fullscreen_watch.active,  # 前台全屏吗（免打扰的补充信号）
            ask_integrations=self._ask_integrations,  # 你问的话它先问过集成再走 AI
            home_spot=self.pet_home.footing,  # 它自己要睡的时候走回小窝
            high_contrast=config.ui.high_contrast,
            dream_for=self._dream_for,  # 睡着以后头顶偶尔冒出的那个小梦泡
        )
        self.sim.attach_sink(self.window)
        self.settings: Optional[object] = None
        self._card_dialog: Optional[object] = None
        self._report_dialog: Optional[object] = None  # 陪伴周报的小窗
        self._privacy: Optional[object] = None  # 隐私中心的小窗（非模态：开着也不挡着逗它）
        self._collection: Optional[object] = None  # 收藏册的小窗
        self._note_card: Optional[object] = None  # 心意卡的小窗
        self._wardrobe: Optional[object] = None  # 衣柜的小窗（给它打扮）
        self._album: Optional[object] = None  # 回忆相册的小窗
        self._achievements_page: Optional[object] = None  # 成就页的小窗
        self._portrait: Optional[object] = None  # 「它眼里的你」的小窗
        self._palette: Optional[object] = None  # 命令面板的小窗（用到了才建）
        self._adoption: Optional[object] = None  # 领养的小窗（只在没有存档的第一次出现）
        self._rename: Optional[object] = None  # 改名的小窗
        self._update_timer = None  # 排着的那一次自动检查（单次定时器，到点才联网）
        self._update_worker = None
        self.tray = self._build_tray()
        if config.update.auto_check:
            self._sync_update_watch(True, False)

        # 主人回来时检查有没有「return」时刻的剧情；走进来站定之后看「startup」时刻的
        self.bus.subscribe("pet.owner_back", self._on_owner_back)
        self.bus.subscribe("pet.entered", self._on_entered)
        # 托盘上的专注、番茄钟跟着真实状态走
        self.bus.subscribe("pet.focus_changed", self._on_focus_changed)
        self.bus.subscribe("pet.pomodoro", self._on_pomodoro)
        self.bus.subscribe("pet.character_changed", self._on_character_changed)
        self.bus.subscribe("pet.outfit_changed", self._on_outfit_changed)
        self.plugins.start()  # 配置里打开了的集成，这时才起（默认一个都没有）
        self._sync_fullscreen_watch()  # 日历伴侣开着的话，这才开始看前台
        # 叼回来一样东西：小窝边上摆的那几件跟着换
        self.bus.subscribe("pet.item_found", lambda _event: self._home_trinkets())
        # 你提交了一次（Git 同伴）：它为你冒一串爱心，不说话、不凑过来
        self.bus.subscribe("plugin.git_buddy.new_commit", lambda _event: self.sim.celebrate())
        # 一首没听过的歌响起来了（音乐伴侣）：说一句「这首还没听过」
        self.bus.subscribe("plugin.music.new_track", lambda _event: self.sim.on_new_track())
        # 外面忽然冷下来了（天气伴侣）：说一句「添件衣裳」
        self.bus.subscribe(
            "plugin.weather.temperature_drop", lambda _event: self.sim.on_temperature_drop()
        )
        # 快开会了（日历伴侣）：说一句，落地后再蹦一下
        self.bus.subscribe(
            "plugin.calendar.meeting_soon", lambda _event: self.sim.on_meeting_soon()
        )
        # 划掉一件待办（任务伴侣）：为你高兴一下，不说话、不凑过来
        self.bus.subscribe("plugin.tasks.done", lambda _event: self.sim.celebrate())
        # 待办清空了（任务伴侣）：撒一把彩纸，闲着再说一句
        self.bus.subscribe("plugin.tasks.all_done", lambda _event: self.sim.on_tasks_clear())
        # 复制了个新东西（剪贴板伙伴）：按类型好奇一句，只带类型不带内容
        self.bus.subscribe(
            "plugin.clipboard.copied",
            lambda event: self.sim.on_clipboard(str(event.data.get("what") or "text")),
        )
        # 每周一张的小报：它递出来的时候，把卡片摆到屏幕上给你看
        self.bus.subscribe(
            "pet.weekly_report",
            lambda event: self.show_weekly_report(event.data.get("report")),
        )
        # 气泡出现时把它的话读出来（设置里开了才读，见 _voice_say）
        self.bus.subscribe("pet.said", lambda event: self._voice_say(event.data.get("text")))

        # 全局快捷键（默认关着）：只有你在设置里亲手打开、写了组合键，才会去登记
        self.hotkeys = HotkeyManager(backend=self.hotkey_backend)
        self.hotkeys.triggered.connect(self._on_hotkey)
        self._hotkey_failures: Dict[str, str] = {}  # 没设上的：{动作 id: 原因}
        self._apply_hotkeys(config.hotkeys)

        screen = self.app.primaryScreen()
        rect = screen.availableGeometry() if screen is not None else QRect(0, 0, 800, 600)
        self._start_bounds = Bounds.from_rect(rect)
        self.sim.place_at(rect.right() - 10, rect.bottom() + 1)  # 从屏幕最右边起步
        self.window.move(*self.window._window_pos_for_feet(self.sim.x, self.sim.y))
        self._home_trinkets()
        self.pet_home.apply(config.home)  # 养着小窝的话，桌宠一露面就把它摆出来

    def _chat_context(self) -> str:
        """拼给 AI 对话的当前处境：怎么称呼主人 + 此刻的心情 + 它最近是什么脾气 +
        在一起多久了 + 它记得的事。称呼优先用主人自己说过的名字；没说过就用当前羁绊等级的称呼。"""
        lang = i18n.language()
        addr = self.sim.owner_name or self.sim.bond.level.address(lang)
        parts = []
        if lang.startswith("en"):
            parts.append(f"Call the user '{addr}'.")
        else:
            parts.append(f"称呼用户为「{addr}」。")
        parts.append(self.sim.mood_prompt())
        temper = self.sim.personality.prompt(lang)  # 没有明显的偏向时是空串
        if temper:
            parts.append(temper)
        days = self.sim.stats.days_together()
        if days > 0:
            stage = self.sim.bond.level.display_name(lang)
            if lang.startswith("en"):
                parts.append(f'You have spent {days} days together; you are "{stage}".')
            else:
                parts.append(f"你们在一起 {days} 天了，算是「{stage}」。")
        memory = self.sim.memory_prompt()
        if memory:
            parts.append(memory)
        return " ".join(parts)

    def _on_ask(self, text: str) -> None:
        """你刚对它说了一句话：试着从里面记下名字、要做的事、偏好（只在本地）。"""
        self.sim.remember(text)

    def _ask_integrations(self, text: str):
        """你的一句话，问过开着的集成：答得上返回它答的那句（不联网、不走 AI）。"""
        answer = self.plugins.ask(text)
        return answer.text if answer is not None else None

    def _sync_fullscreen_watch(self) -> None:
        """看前台的线程跟不跟着跑：日历伴侣开着（全屏是会议免打扰的补充信号）、
        或者快捷键开着并且勾了「全屏时不触发」，这才开始看前台。那一条 macOS 上要
        辅助功能授权，不为没人用的功能去弹窗。"""
        hotkeys = self.config.hotkeys
        if self.plugins.is_enabled("calendar") or (hotkeys.enabled and hotkeys.ignore_fullscreen):
            self._fullscreen_watch.start()
        else:
            self._fullscreen_watch.stop()

    def _on_character_changed(self, event) -> None:
        """换了角色：对话记录是各存各的，接上新角色自己的那一份。"""
        self.conversation.switch_character(str(event.data.get("character") or ""))

    def _dream_for(self, used: Tuple[str, ...]) -> Optional[Any]:
        """它睡实了一会儿，窗口来问：这会儿做个什么梦？没有可梦的就返回 None；
        有就是一个 ``render.dream.Dream``（这里不写进类型标注，是为了不在导入本模块时拉起 Qt）。

        梦的是这一天里你们一起做过的事（一起专注过的番茄钟、熬过的夜、摸头、聊天、
        叼回来的东西、吃过的东西），后半夜梦的是刚过去的那一天。它有事没告诉你的时候，
        偶尔会梦到那个剪影。这里只是替窗口挑一个，不改它自己的状态：睡着还是睡着。
        """
        from deskling.behavior.personality import yesterday_key
        from deskling.behavior.stats import day_key
        from deskling.render.dream import pick_dream

        sim = self.sim
        if sim.bond.level.level < DREAM_MIN_BOND:
            return None
        now = time.time()
        key = day_key(now)
        day = sim.stats.days.get(key)
        if day is None and yesterday_key(now) in sim.stats.days:
            key = yesterday_key(now)  # 过了午夜：梦的是刚才那一天
            day = sim.stats.days[key]
        # 这一天还什么都没记下、只是叼回来过东西：那就只梦那一件，不多不少
        story = sim.story
        return pick_dream(
            day,
            echo=story is not None and story.waiting(),
            fetched=any(str(stamp).startswith(key) for stamp in sim.collection.items.values()),
            fed=day.feeds if day is not None else 0,
            used=used,
            rng=self._dream_rng,
        )

    def _cursor_pos(self) -> Optional[Tuple[int, int]]:
        """鼠标此刻在屏幕上的位置。拿不到（或者还没有 QApplication）就是 None。"""
        from PySide6.QtGui import QCursor

        try:
            pos = QCursor.pos()
            return int(pos.x()), int(pos.y())
        except Exception:  # noqa: BLE001 - 只是锦上添花，拿不到就照常
            return None

    def _screen_is_off(self) -> bool:
        """屏幕是不是锁着或者黑着。平台层拿不到答案、或者出了错，都当「还亮着」。"""
        try:
            return bool(pet_platform.screen_locked() or pet_platform.screen_off())
        except Exception:  # noqa: BLE001 - 不能因为问不出来把桌宠冻住
            return False

    def _weather_accessories(self) -> Tuple[str, ...]:
        """天气给的：下雨撑伞、够热扇扇子。伞和扇是天气自己给的，衣柜里挑不到；
        问不到天气（或者事实过期了）就什么都不戴，画面回到平常的样子。"""
        return accessories_for(self.world.get("weather.condition"), self.world.get("weather.temp"))

    def _worn(self) -> Tuple[str, ...]:
        """此刻它身上戴着的配饰 id，按画的先后：节日要它戴的、天气给的，加上你在
        衣柜里给它挑的。同一个位置挤在一起时节日和天气优先（那几天你挑的先收着）。"""
        return tuple(
            item.id
            for item in dress(
                (*self.festivals.accessories(time.time()), *self._weather_accessories()),
                self.sim.outfit,
            )
        )

    def _on_outfit_changed(self, _event) -> None:
        """你在衣柜里给它戴上或摘下了一件：马上落盘，画面下一拍就换过来。"""
        self._persist()
        self.window.refresh_outfit()

    def _effects(self, now: float) -> Tuple[str, ...]:
        """屏幕上此刻该有的节日小物（飘雪、灯笼、福字）。

        福字多一个来路：春节篇里它送给你的那张，贴上了就一直贴到年味散了。
        """
        effects = list(self.festivals.effects(now))
        story = self.sim.story
        if (
            "fu_sticker" not in effects
            and story is not None
            and "fu_sticker" in story.items
            and self.festivals.enabled
            and self.festivals.in_spring_season(now)
        ):
            effects.append("fu_sticker")
        return tuple(effects)

    def _on_owner_back(self, event) -> None:
        self._hand_note_card(event.at)
        beat = self.sim.story_due("return", event.at)
        if beat is not None:
            self.sim.start_scene(beat, event.at)

    def _on_entered(self, _event) -> None:
        """走进来、到了老地方：过一会儿（先把见面那口气喘匀）再开讲开场剧情。
        头一回见面的话，先在旁边开那场小小的领养。"""
        from PySide6.QtCore import QTimer

        self.show_adoption()
        # 先包好防护再交给定时器：到点真的会跑一遍（包在 lambda 里只是把包装好又扔了）
        QTimer.singleShot(int(ARRIVAL_STORY_DELAY_SEC * 1000), self._guarded(self._after_arrival))

    def _after_arrival(self) -> None:
        """站定之后的事：过节的话蹦一下；有该在开场讲的剧情就开讲；今天有给你的心意卡就递上来。
        这会儿窗口已经藏起来了（比如你点了托盘的「藏起来」）就先不讲，留着。"""
        if not self.window.isVisible() or self.sim.is_paused:
            return
        now = time.time()
        self.sim.festival_reaction(now)
        beat = self.sim.story_due("startup", now)
        if beat is not None:
            self.sim.start_scene(beat, now)
        self._hand_note_card(now)  # 正在讲故事的话它会等下一轮

    # ------------------------------------------------------------ 心意卡、收藏册
    def _hand_note_card(self, now: Optional[float] = None) -> bool:
        """今天该给你的那张心意卡，挑一个不打扰的时候递上来。一年只这一天、一天只一次。
        今天还有该发给你的节日奖励（劳动节的奖章）的话，先发奖章，卡留给下一次。

        此刻不合适（你把它藏着、它在专心陪你、正在讲故事、免打扰时段）就先不递，返回 False，
        等下一次再问。"""
        sim = self.sim
        if not self.window.isVisible() or sim.is_paused or sim.is_quiet or sim.in_scene:
            return False
        now = time.time() if now is None else now
        if sim.overlay == "listen" or sim.policy.is_quiet_hours(now):
            return False
        if self._grant_festival_reward(now):
            return True
        if self.festivals.take_card(now) is None:
            return False
        self.sim.progress_dirty = True  # 「今年给过了」要记下来，同一天重启不再给第二张
        self.sim.speak(i18n.tr("card_hand_line"))
        self.show_note_card(now)
        return True

    def _grant_festival_reward(self, now: float) -> bool:
        """此刻在档的节日里，有该发给你的奖励（劳动节的勤劳奖章）就发：
        说一句它的话，东西记进口袋和收藏册。一年一天、一生一枚。
        返回这次有没有真的发。"""
        good = self.festivals.grant_reward(now)
        if good is None:
            return False
        self.sim.progress_dirty = True  # 「发过了」要记下来，重启不重发
        self.sim.speak(good.line(i18n.language()))
        return True

    def _write_note_card(self, now: float):
        """照今天给卡的是哪个节日写一张卡（每次打开都重新写，永远是新的）。"""
        from deskling.behavior.cards import (
            labor_card,
            mothers_day_card,
            valentine_card,
            wellbeing_card,
        )

        lang = i18n.language()
        pet_name = self._pet_name()
        if any(ev.card and ev.id == "labor_day" for ev in self.festivals.active(now)):
            return labor_card(now, lang, pet_name=pet_name)
        if any(ev.card and ev.id == "mothers_day" for ev in self.festivals.active(now)):
            return mothers_day_card(now, lang, pet_name=pet_name)
        if any(ev.card and ev.id == "wellbeing_day" for ev in self.festivals.active(now)):
            return wellbeing_card(now, lang, pet_name=pet_name)
        return valentine_card(
            now,
            lang,
            pet_name=pet_name,
            owner_name=self.sim.owner_name,
            adopted_at=self.sim.adopted_at,
            stats=self.sim.stats,
            memories=self.sim.memory.items,
        )

    def _card_day_today(self, now: float) -> bool:
        """今天是不是给过心意卡（重启之后也还认得）。"""
        from deskling.behavior.stats import day_key

        return day_key(now) in self.festivals.to_dict().get("card_days", ())

    def show_note_card(self, now: Optional[float] = None) -> None:
        """回看今天它给你的那张心意卡（非模态）。"""
        from deskling.ui.note_card import NoteCardDialog

        dialog = self._note_card
        if dialog is None:
            dialog = NoteCardDialog(
                self._write_note_card(now),
                save_dir=self.home,
                paw="bird" if self.sim.character_id in BIRD_FEET else "cat",
            )
            self._note_card = dialog
            dialog.finished.connect(self._forget_window("_note_card"))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def show_collection(self) -> None:
        """它的收藏册（非模态）：叼回来的小东西，和它送你的那几样纪念物。
        已经开着就换成此刻的样子（它刚又叼回来一件的话，开着的册子也跟上）。"""
        from deskling.ui.collection_book import CollectionBookDialog

        lang = i18n.language()
        book = self.sim.collection
        found = [
            (item.emoji, item.name(lang), item.note(lang), book.items.get(item.id, ""))
            for item in book.trinkets()
            if item.id in book.items
        ]
        story = self.sim.story
        gifts = [(emoji, name, "") for emoji, name in (story.keepsakes(lang) if story else ())]
        # 节日里赢来、发到手的（元宵的小灯笼、劳动节的奖章）：和剧情纪念物摆同一组
        gifts += [(emoji, name, "") for emoji, name in self.festivals.reward_pocket(lang)]
        dialog = self._collection
        if dialog is None:
            dialog = CollectionBookDialog(
                found, len(book.missing()), gifts=gifts, pet_name=self._pet_name()
            )
            self._collection = dialog
            dialog.finished.connect(self._forget_window("_collection"))
        else:
            dialog.set_items(found, len(book.missing()), gifts=gifts)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def show_wardrobe(self) -> None:
        """给它打扮（非模态的小窗）：能挑的配饰按位置摆开，点一下戴上、再点一下摘下。
        已经开着的话先把它现在的样子重新读一遍（换过角色、别处改过打扮）。"""
        from deskling.ui.wardrobe import WardrobeDialog

        dialog = self._wardrobe
        if dialog is None:
            dialog = WardrobeDialog(
                wear=self.sim.wear,
                take_off=self.sim.take_off,
                outfit=lambda: self.sim.outfit,
                look=lambda: (self.sim.character_id, self.sim.variant),
                festival=lambda: self.festivals.accessories(time.time()),
                owned=self.sim.owned_accessories,
                festival_name=self._festival_name,
            )
            self._wardrobe = dialog
            dialog.finished.connect(self._forget_window("_wardrobe"))
        else:
            dialog.refresh()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    # ------------------------------------------------------------ 回忆相册
    def _album_entries(self) -> List[Any]:
        """把存档里的共同经历聚合成相册条目；快照有变就写回存档。"""
        from deskling.behavior import album as album_mod

        entries, shelf = album_mod.refresh(
            self.state,
            stories=self.sim.story.stories if self.sim.story is not None else (),
            lang=i18n.language(),
            festival_names=self.festivals.name_table(),
        )
        saved = shelf.to_dict()
        if saved != self.state.album:
            self.state.album = saved
            self.sim.progress_dirty = True  # 快照固化了新的里程碑，跟着下次存盘落下去
        return entries

    def show_album(self) -> None:
        """回忆相册（非模态）：你们一起经过的事，摆成一条从相识到今天的线。
        已经开着就换成此刻的样子（刚又发生了值得记的事的话，开着的相册也跟上）。"""
        from deskling.ui.album import AlbumDialog

        dialog = self._album
        if dialog is None:
            dialog = AlbumDialog(self._pet_name(), on_remove=self._hide_album_entry)
            self._album = dialog
            dialog.finished.connect(self._forget_window("_album"))
        dialog.set_entries(self._album_entries())
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _hide_album_entry(self, entry_id: str) -> None:
        """在相册里删掉一条：记进存档的 album 段，开着的相册立刻少这一行。
        删的是它在相册里的位置，不是那段经历——数据还在它原来的地方。"""
        from deskling.behavior.album import AlbumShelf

        shelf = AlbumShelf.from_dict(self.state.album)
        if not shelf.hide(entry_id):
            return
        self.state.album = shelf.to_dict()
        self.sim.progress_dirty = True
        dialog = self._album
        if dialog is not None:
            dialog.set_entries(self._album_entries())

    # ------------------------------------------------------------ 成就页
    def show_achievements(self) -> None:
        """成就页（非模态）：到了手的小徽章按到手先后摆一摆。
        没到手的不出现——不提示进度，得了才知道。"""
        from deskling.ui.achievements import AchievementsDialog

        earned = sorted(self.sim.achievements.got.items(), key=lambda kv: (kv[1], kv[0]))
        dialog = self._achievements_page
        if dialog is None:
            dialog = AchievementsDialog(self._pet_name())
            self._achievements_page = dialog
            dialog.finished.connect(self._forget_window("_achievements_page"))
        dialog.set_items(earned)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    # ------------------------------------------------------------ 它眼里的你
    def show_portrait(self) -> None:
        """「它眼里的你」（非模态）：半年的陪伴摆成热力图和两条线，配几句画像。
        全部从陪伴统计和羁绊升级里现算，不新采集任何东西。"""
        from deskling.behavior.portrait import build
        from deskling.ui.portrait import PortraitDialog

        data = build(self.sim.stats, now=time.time(), bond_reached=self.sim.bond.reached)
        dialog = self._portrait
        if dialog is None:
            dialog = PortraitDialog(self._pet_name())
            self._portrait = dialog
            dialog.finished.connect(self._forget_window("_portrait"))
        dialog.set_portrait(data)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    # ------------------------------------------------------------ 领养、改名
    def show_adoption(self) -> None:
        """头一回见面时开领养的小窗（非模态）：挑一只、起个名、点一下它刚来时的性子。

        办过一回就不再来——老存档没有这个记号，一律当作办过。它这会儿藏着或者被暂停了
        （你刚点了托盘的「藏起来」）就先不开，记号留着，下回见面再开。"""
        if self.state.introduced or not self.window.isVisible() or self.sim.is_paused:
            return
        from deskling.ui.onboarding import AdoptionDialog

        dialog = self._adoption
        if dialog is None:
            dialog = AdoptionDialog(
                pick=self._morph,
                look=lambda: (self.sim.character_id, self.sim.variant),
                anchor=self._anchor,
            )
            self._adoption = dialog
            dialog.finished.connect(self._finish_adoption)
        else:
            dialog.refresh()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _finish_adoption(self, _result: int) -> None:
        """领养的小窗关了（办完了、先这样、直接关掉都一样）：起了的名、挑了的性子从这会儿起算数。"""
        dialog, self._adoption = self._adoption, None
        if dialog is None:
            return
        name, picks = dialog.name(), dialog.picks()
        dialog.deleteLater()
        self.state.introduced = True
        self.state.name = name
        self.sim.personality.tint(picks)  # 都是「顺其自然」就什么都不动
        self._persist()
        self._refresh_pet_name()
        if name:
            self._speak_if_free(i18n.tr("adopt_line_named", name=name))
        else:
            self._speak_if_free(i18n.tr("adopt_line_unnamed"))

    def _morph(self, character_id: str, variant_id: str) -> bool:
        """领养的小窗里点了哪一格，就换成那一只（和右键菜单里换角色、换形态走同一条路）。
        返回屏幕上现在是不是它。"""
        self.sim.set_character(character_id)
        self.sim.set_variant(variant_id)
        self._persist()
        return (self.sim.character_id, self.sim.variant) == (character_id, variant_id)

    def show_rename(self) -> None:
        """右键菜单里的「改名字…」：小窗（非模态），改完或者清空都马上算数。"""
        from deskling.ui.onboarding import RenameDialog

        dialog = self._rename
        if dialog is None:
            dialog = RenameDialog(
                name=self.state.name,
                look=lambda: (self.sim.character_id, self.sim.variant),
                anchor=self._anchor,
            )
            self._rename = dialog
            dialog.finished.connect(self._finish_rename)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _finish_rename(self, result: int) -> None:
        """改名的小窗关了：「就叫这个」才改（取消、直接关掉都不动），改完它自己说一声。"""
        from PySide6.QtWidgets import QDialog

        dialog, self._rename = self._rename, None
        if dialog is None:
            return
        name = dialog.name()
        dialog.deleteLater()
        if result != QDialog.DialogCode.Accepted.value or name == self.state.name:
            return
        self.state.name = name
        self._persist()
        self._refresh_pet_name()
        if name:
            self._speak_if_free(i18n.tr("adopt_line_renamed", name=name))
        else:
            variant = self.sim.character.variant(self.sim.variant).display(i18n.language())
            self._speak_if_free(i18n.tr("adopt_line_cleared", variant=variant))

    def _anchor(self):
        """领养、改名的小窗摆在哪儿：桌宠的窗口旁边，它所在的那块屏幕里。"""
        return self.window.frameGeometry(), self.window.screen_rect()

    def _speak_if_free(self, line: str) -> None:
        """它藏着、被暂停、在讲故事、在专心陪你的时候，这句话就先不说了。"""
        sim = self.sim
        if not self.window.isVisible() or sim.is_paused or sim.is_quiet or sim.in_scene:
            return
        sim.speak(line)

    def _dismiss(self, name: str) -> None:
        """应用要退出了：把这个小窗收走。收的时候不发「关掉了」的信号——这会儿不算它办完了。"""
        dialog = getattr(self, name, None)
        setattr(self, name, None)
        if dialog is None:
            return
        dialog.blockSignals(True)
        dialog.close()
        dialog.deleteLater()

    def _refresh_pet_name(self) -> None:
        """它叫什么变了：托盘图标上的提示语跟着换。"""
        if self.tray is not None:
            self.tray.refresh_tooltip()

    def _ai_role(self) -> str:
        """AI 眼里它是谁。起了名就把名字带上（提示词是中文的，这句也跟着是中文的）。"""
        role = self.sim.character.role_name(self.sim.variant)
        name = self.state.name
        return f"名叫「{name}」的{role}" if name else role

    def _festival_name(self, festival_id: str, lang: str) -> str:
        """一个节日的名字（衣柜里说「过了哪个节就有了」时用）；表里没有这个节日就原样给回 id。"""
        festival = self.festivals.find(festival_id)
        return festival.display_name(lang) if festival is not None else festival_id

    def _pet_name(self) -> str:
        """它叫什么：你给它起了名就是那个名，没起就按形态叫（心意卡上的落款、收藏册的标题）。"""
        return self.state.name or self.sim.character.variant(self.sim.variant).display(
            i18n.language()
        )

    def _forget_window(self, name: str) -> Callable[[int], None]:
        """小窗关掉了：放开手里的引用，下一次打开重新搭一个（内容永远是此刻的）。"""

        def forget(_result: int) -> None:
            setattr(self, name, None)

        return forget

    def _side_windows(self) -> List[Any]:
        """此刻手里拿着的小窗（陪伴卡、隐私中心、收藏册、心意卡、衣柜、相册、领养、改名）：
        换字号、换语言时要跟着换。"""
        return [
            widget
            for widget in (
                self._card_dialog,
                self._privacy,
                self._collection,
                self._note_card,
                self._wardrobe,
                self._album,
                self._achievements_page,
                self._portrait,
                self._adoption,
                self._rename,
            )
            if widget is not None
        ]

    def _on_focus_changed(self, event) -> None:
        if self.tray is not None:
            self.tray.set_focus(bool(event.data.get("on")))

    def _on_pomodoro(self, event) -> None:
        if self.tray is not None:
            self.tray.set_pomodoro(
                event.data.get("kind") in ("started", "work_done"),
                int(event.data.get("remaining") or 0),
            )

    @staticmethod
    def _guarded(fn: Callable[[], None]) -> Callable[[], None]:
        """包住定时器回调：出错只记日志，不让它穿到 Qt 那一层。"""

        def run():
            try:
                fn()
            except Exception:  # noqa: BLE001
                log.exception("%s 出错，已忽略", getattr(fn, "__name__", fn))

        return run

    def show_companion_card(self) -> None:
        """打开陪伴卡窗口（非模态）。"""
        import time as _time

        from deskling.ui.companion_card import CompanionCardDialog

        old = self._card_dialog
        if old is not None:
            old.close()
        lang = i18n.language()
        pet_name = self._pet_name()  # 起了名就是那个名，没起按形态叫
        lt = _time.localtime()
        year = str(lt.tm_year - 1) if (lt.tm_mon == 1 and lt.tm_mday == 1) else ""
        dialog = CompanionCardDialog(
            pet_name,
            self.sim.stats,
            year=year,
            lang=lang,
            save_dir=self.home,
        )
        self._card_dialog = dialog
        dialog.show()
        dialog.raise_()

    def show_weekly_report(self, report) -> None:
        """把每周小报的卡片摆出来（非模态）。report 是 sim 递来的 WeeklyReport；
        拿不到（比如关掉后又发了一遍）就不摆。"""
        from deskling.ui.report import WeeklyReportDialog

        if report is None:
            return
        old = self._report_dialog
        if old is not None:
            old.close()
        dialog = WeeklyReportDialog(
            report,
            self._pet_name(),
            lang=i18n.language(),
            save_dir=self.home,
            open_portrait=self.show_portrait,
        )
        self._report_dialog = dialog
        dialog.show()
        dialog.raise_()

    def _companion_summary(self):
        lang = i18n.language()
        return (
            self.sim.bond.level.display_name(lang),
            self.sim.stats.days_together(),
            self.sim.stats.hours(),
        )

    def _persist(self) -> None:
        self.state.character = self.sim.character_id
        self.state.variant = self.sim.variant
        self.state.muted = self.sim.muted
        self.state.bond = self.sim.bond.to_dict()
        self.state.mood = self.sim.mood.to_dict()
        self.state.stats = self.sim.stats.to_dict()
        self.state.personality = self.sim.personality.to_dict()  # 它最近是什么脾气
        self.state.collection = self.sim.collection.to_dict()  # 叼回来的小东西
        self.state.outfit = self.sim.outfit  # 你给它挑的那一身
        self.state.wardrobe = self.sim.wardrobe.to_dict()  # 到过手、此刻算不出来的那几件
        self.state.achievements = self.sim.achievements.to_dict()  # 到了手的小徽章
        story = self.sim.story
        if story is not None:
            # 进度清空过（你在隐私中心里删了它）就写回空的，存档里不再留着上一回那一份
            self.state.story = story.progress() if story.has_progress() else {}
        self.state.respond = self.sim.policy.to_dict()  # 今天说过的话（重启后也不重复）
        self.state.memory = self.sim.memory.to_dict()
        self.state.festivals = self.festivals.to_dict()
        if self.store.save(self.state) and self.sync.active():
            self.sync.export()  # 存下来了才镜像过去：同步文件夹里始终是上次存好的那份

    # ------------------------------------------------------------ 菜单、托盘、设置共用的回调
    def _hooks(self) -> Dict[str, Callable]:
        """右键菜单和托盘共用的开关。每次都现问真实状态，不另存一份。"""
        return {
            "toggle_focus": self.set_focus,
            "is_focus": lambda: self.sim.focus_mode,
            "toggle_pomodoro": self.toggle_pomodoro,
            "pomodoro_active": lambda: self.sim.pomodoro.active,
            "pomodoro_remaining": lambda: self.sim.pomodoro_left,
            "toggle_festivals": self.set_festivals,
            "festivals_enabled": lambda: self.festivals.enabled,
        }

    def _food_hooks(self) -> Dict[str, Callable]:
        """能喂的东西、怎么喂：右键菜单和托盘问的是同一处。"""
        return {"feed_items": self.feed_items, "feed": self.feed}

    def _menu_hooks(self) -> Dict[str, Callable]:
        """右键菜单的那一份：和托盘共用的那几个开关，加上托盘没有的「给它打扮」、
        「它的小口袋」「改名字」「小窝」和只在这一刻才有的几样（猜灯谜、收藏册……）。"""
        return dict(
            self._hooks(),
            **self._food_hooks(),
            extra_items=self.extra_items,
            pocket_items=self.pocket_items,
            open_wardrobe=self.show_wardrobe,
            show_album=self.show_album,
            show_achievements=self.show_achievements,
            show_portrait=self.show_portrait,
            home_menu=self._home_menu,
            rename_pet=self.show_rename,
        )

    # ------------------------------------------------------------ 小窝
    def _home_is_clear(self) -> bool:
        """现在适不适合把小窝摆出来：桌宠露着，屏幕没锁。你把桌宠藏进托盘，小窝也跟着收。"""
        return self.window.isVisible() and not self._watch.locked

    def _home_menu(self, menu) -> None:
        """桌宠右键菜单里的「小窝」子菜单：有没有、暂时收不收起来、放在哪个角、哪块屏幕。"""
        from deskling.ui.home import fill_home_menu

        fill_home_menu(menu, self.config.home, self._home_actions())

    def _home_actions(self) -> Any:
        """小窝菜单上点下去做的事：都是改一项设置，和设置窗口保存走同一条路。"""
        from deskling.ui.home import HomeActions

        return HomeActions(
            set_enabled=lambda on: self._patch_config("home", "enabled", bool(on)),
            set_hidden=lambda on: self._patch_config("home", "hidden", bool(on)),
            set_corner=lambda corner: self._patch_config("home", "corner", str(corner)),
            set_screen=lambda name: self._patch_config("home", "screen", str(name)),
        )

    def _play_with_toy(self) -> None:
        """点了小窝的玩具：它玩一小下（跳一下），和右键菜单里的指令是一回事。
        它不在小窝这块屏上、藏在托盘里、正在谢幕，就不理——点玩具不该把它拽过来。"""
        if self.sim.is_exiting or not self.window.isVisible():
            return
        if self.pet_home.screen_rect() != self.window.screen_rect():
            return
        self.sim.command("jump")

    def _home_trinkets(self) -> None:
        """小窝边上摆着它最近叼回来的那几样（最多三件，只是摆设）。"""
        self.pet_home.set_trinkets([item.emoji for item in self.sim.collection.trinkets()])

    def set_focus(self, on: bool) -> bool:
        """菜单、托盘上的「专注模式」：勾上是强制专注，取消勾选是这一次先不专注
        （等你停下手里的事，自动判断就恢复了）。"""
        return self.sim.set_focus_manual(bool(on))

    def toggle_pomodoro(self) -> bool:
        """开始 / 停止番茄钟，返回现在是不是在计时。"""
        return self.sim.toggle_pomodoro()

    def pocket_items(self) -> List[Tuple[str, str]]:
        """口袋里的东西：剧情里送你的纪念物，加年味期攒到的年货和红包小玩意。"""
        lang = i18n.language()
        items = list(self.sim.story.keepsakes(lang)) if self.sim.story is not None else []
        return items + list(self.festivals.pocket(lang))

    def feed_items(self) -> List[Tuple[str, str, str]]:
        """此刻能喂的：[(吃的 id, 名字, 图标), …]。过节那几天的在前（鱼、汤圆、饺子），
        平时是它自己的那几样（每只角色不同，见 foods.json）。

        它在专心陪你、或者正往外走的时候给空：列了也是白点。"""
        if self.sim.is_quiet or self.sim.is_exiting:
            return []
        lang = i18n.language()
        foods = self.sim.foods
        out: List[Tuple[str, str, str]] = []
        for food_id, label in self.festivals.menu_foods(time.time(), lang):
            known = foods.find(self.sim.character_id, food_id) if foods is not None else None
            icon = FESTIVAL_FOOD_ICONS.get(food_id, "") or (known.emoji if known else "")
            out.append((food_id, label, icon))
        everyday = foods.menu(self.sim.character_id, lang) if foods is not None else []
        # 过节那几样排在前面；平时也有同名的（企鹅的小鱼）就不列两遍
        festive = {food_id for food_id, _label, _icon in out}
        out.extend(food for food in everyday if food[0] not in festive)
        return out

    def feed(self, food: str, emoji: str = "") -> None:
        """喂它一口（右键菜单和托盘都走这里）。

        和你点开右键菜单是一回事：正在放的剧情、脚下的灯谜先收起；睡着的话叫醒它吃；
        你把它藏在托盘里点的，先请它回到屏幕上——吃完不会自己再藏回去。"""
        self.sim.interrupt()
        if self.sim.state == "sleep":
            self.sim.command("wake")
        if not self.window.isVisible():
            self.window.set_hidden(False)
        self.window.feed(food, emoji)

    def extra_items(self) -> List[Tuple[str, str, Callable[[], None]]]:
        """「此刻才有的几样」：[(图标, 菜单上的字, 点下去做的事), …]。过完这一天就没有了。

        收藏册要它叼回来过东西才出：没开始攒的时候，不拿一个空册子提醒你。"""
        now = time.time()
        sim = self.sim
        items: List[Tuple[str, str, Callable[[], None]]] = []
        if self.festivals.riddles(now) and not sim.policy.is_quiet_hours(now):
            items.append((RIDDLE_ICON, i18n.tr("menu_riddle"), self.start_riddle))
        if sim.collection.count > 0:
            items.append((COLLECTION_ICON, i18n.tr("menu_collection"), self.show_collection))
        if self._card_day_today(now):
            items.append((NOTE_CARD_ICON, i18n.tr("menu_note_card"), self.show_note_card))
        return items

    def start_riddle(self) -> bool:
        """出一道今天还没问过的灯谜。和喂它一样：先把手头的事放下，睡着就叫醒。"""
        self.sim.interrupt()
        if self.sim.state == "sleep":
            self.sim.command("wake")
        if not self.window.isVisible():
            self.window.set_hidden(False)
        return self.sim.start_riddle(time.time())

    def set_festivals(self, on: bool) -> bool:
        """菜单、托盘上的「节日模式」。它是一项设置：写进配置文件，下次启动还记得。
        返回有没有写成功（没写成功的话这一次运行里照样生效）。"""
        return self._patch_config("behavior", "festivals_enabled", bool(on))

    def _patch_config(self, section: str, key: str, value: Any) -> bool:
        """改一项设置并立刻生效，和设置窗口保存走同一条路。配置文件写不进去
        （目录只读、权限不够）就只改内存里的这一份，这一次运行里照样生效。

        生效用的是内存里这份改过的完整配置，不去盘上重读：盘上的文件可能还没有
        别的段落（首次运行、老版本留下的配置），重读会把运行中的设置悄悄重置回
        默认——比如语言被顶回系统语言，界面当场换一套字。"""
        part = getattr(self.config, section, None)
        if is_dataclass(part) and hasattr(part, key):
            config = replace(self.config, **{section: replace(part, **{key: value})})
        else:
            config = self.config
        written = write_config(self.home / paths.CONFIG_FILE, {section: {key: value}})
        self.apply_settings(config, self.sim.muted)
        return written

    def _on_festivals_toggled(self, on: bool) -> None:
        """节日模式的开关变了：屏幕上的小物、戴着的配饰、托盘上的勾，都立刻跟上。
        关掉的时候，节日篇放了一半的那段先搁下——不算看过，等你再打开（或者明年）还会讲。"""
        if not on:
            story = self.sim.story
            playing = story.playing if story is not None else None
            if playing is not None and playing.seasonal and not story.is_replay:
                self.sim.cancel_scene()
            self.window.npc.hide_now()
        self.window.refresh_festivals()
        if self.tray is not None:
            self.tray.set_festivals(on)

    def memories(self) -> List[Tuple[str, str, str]]:
        """设置窗口「记忆」页的清单：[(id, 类型, 内容), …]。"""
        return [(it.id, it.kind, it.content) for it in self.sim.memory.items]

    def forget_memory(self, memory_id: str) -> None:
        """忘掉一件事：马上落盘，重启之后也不会又想起来。"""
        if self.sim.forget(memory_id):
            self._persist()

    def forget_all_memories(self) -> None:
        self.sim.forget_all()
        self._persist()

    def _reload_stories(self) -> None:
        """换了界面语言：剧情换成新语言的台词。看过的、选过的、拿到的都留着；
        正在放的那段先搁下，以后用新语言从头讲。"""
        from deskling.behavior.story import StoryPlayer, load_stories

        story = self.sim.story
        if story is None:
            return
        progress = story.progress()
        self.sim.cancel_scene()
        self.sim.story = StoryPlayer(load_stories(lang=i18n.language()), progress=progress)
        if self.sim.story.has_progress():
            self.state.story = self.sim.story.progress()

    def _build_tray(self):
        """托盘图标。系统没有托盘（比如 offscreen、有些 Linux 桌面）就返回 None。"""
        from PySide6.QtWidgets import QSystemTrayIcon

        from deskling.ui.tray import TrayIcon

        if not QSystemTrayIcon.isSystemTrayAvailable():
            log.debug("这个系统没有托盘，跳过托盘图标")
            return None
        tray = TrayIcon(
            is_hidden=lambda: not self.window.isVisible(),
            set_hidden=self.window.set_hidden,
            is_muted=lambda: self.sim.muted,
            set_muted=self.set_muted,
            toggle_chat=self.window.toggle_chat,
            open_settings=self.open_settings,
            quit_app=self.window.request_quit,
            character=self.sim.character_id,
            variant=self.sim.variant,
            pet_name=lambda: self.state.name,  # 托盘图标上的提示语：你给它起的名字
            **self._hooks(),
            extras=self.extra_items,
            **self._food_hooks(),
        )
        self.bus.subscribe(
            "pet.state_changed",
            lambda e: tray.set_awake(e.data.get("new") != "sleep"),
        )
        # 托盘头像跟着桌宠走：换了角色或形态就跟着换
        self.bus.subscribe(
            "pet.character_changed",
            lambda e: tray.set_character(e.data.get("character")),
        )
        self.bus.subscribe(
            "pet.variant_changed",
            lambda e: tray.set_variant(e.data.get("variant")),
        )
        return tray

    def set_muted(self, muted: bool) -> None:
        self.sim.set_muted(muted)
        self._persist()

    def _voice_say(self, text: object) -> None:
        """气泡出现了：把它的话读出来。设置里没开就不读；静音不读；音量是 0 不读。
        免打扰时段、开会里的话在行为那边（respond.py）就被挡下了，到不了这儿。"""
        if not text or not self.config.sound.voice or self.sim.muted:
            return
        self.voice.say(
            str(text),
            self.sim.character_id,
            i18n.language(),
            self.player.volume,
        )

    def preview_voice(self) -> None:
        """设置里的「试听一句」：用当前角色的声音读一句固定的话。你自己点的这一下，
        静音也响；音量还是跟着全局的走。"""
        self.voice.say(
            i18n.tr("voice_preview_line"),
            self.sim.character_id,
            i18n.language(),
            self.player.volume,
        )

    # ------------------------------------------------------------ 备份与迁移
    def backup_to_file(self, path: str, password: str) -> Optional[str]:
        """设置里「备份到文件」：存档加配置装进一份带密码的文件。
        成功返回 None；失败返回界面上那句话的键（backup_failed_io）。"""
        from deskling.core.config import full_values
        from deskling.state import backup as backup_tools

        try:
            backup_tools.export_backup(
                Path(path),
                password,
                store_data=self.state.to_dict(),
                config_data=full_values(self.config),
            )
        except backup_tools.BackupError as e:
            return f"backup_failed_{e.reason}"
        except Exception:  # noqa: BLE001 - 备份失败不能带崩设置窗口
            log.exception("备份到 %s 失败", path)
            return "backup_failed_io"
        return None

    def import_from_file(self, path: str, password: str) -> Optional[str]:
        """设置里「从备份导入」：解开备份，现在的存档先留一份，导入的排进队
        （写一份待迁移文件，下次启动读到的就是它——运行中的它不动）。
        成功返回 None；失败返回那句话的键。"""
        from deskling.state import backup as backup_tools

        try:
            payload = backup_tools.import_backup(Path(path), password)
        except backup_tools.BackupError as e:
            return f"import_failed_{e.reason}"
        except Exception:  # noqa: BLE001
            log.exception("导入 %s 失败", path)
            return "import_failed_io"
        if not backup_tools.queue_pending_import(self.home, payload["store"]):
            return "import_failed_io"
        self._keep_before_import()
        return None

    def _keep_before_import(self) -> None:
        """导入排队成功后，把现在的存档先拷一份到 backups/before-import.json。"""
        from deskling.state import backup as backup_tools

        source = self.home / paths.STATE_FILE
        if not source.is_file():
            return
        try:
            folder = source.parent / backup_tools.BACKUPS_DIR
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(source), str(folder / "before-import.json"))
        except OSError:
            log.exception("导入前的存档留底没写成")

    def open_settings(self) -> None:
        """打开设置窗口。已经开着就把它提到前面。"""
        from deskling.ui.settings import SettingsDialog

        if self.settings is None:
            self.settings = SettingsDialog(
                self.config,
                home=self.home,
                muted=self.sim.muted,
                on_save=self.apply_settings,
                diagnose=lambda: describe(self.home, self.config),
                character=self.sim.character_id,
                variant=self.sim.variant,
                companion=self._companion_summary,
                show_card=self.show_companion_card,
                memories=self.memories,
                forget_memory=self.forget_memory,
                clear_memories=self.forget_all_memories,
                personality=self.personality_snapshot,
                reset_personality=self.reset_personality,
                open_privacy=self.open_privacy,
                chat_history_count=lambda: self.chat_store.count(),
                clear_chat_history=self.clear_chat_history,
                hotkeys_supported=pet_platform.hotkey_supported,
                hotkey_failures=lambda: dict(self._hotkey_failures),
                integrations=self.plugins,
                preview_voice=self.preview_voice,
                backup_to=self.backup_to_file,
                restore_from=self.import_from_file,
            )
            self.settings.finished.connect(self._forget_settings)
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    # ------------------------------------------------------------ 它的脾气、你的数据
    def personality_snapshot(self) -> Dict[str, float]:
        """它最近在三根轴上各偏向多少（-1 ~ 1），给设置窗口画那三根小条用。"""
        from deskling.behavior.personality import AXES

        return {axis: self.sim.personality.value(axis) for axis in AXES}

    def reset_personality(self) -> bool:
        """设置里「忘掉它的脾气」：回到没有明显偏向的样子。返回原来是不是真有偏向。"""
        changed = self.sim.personality.reset()
        self.sim.progress_dirty = True
        self._persist()
        return changed

    def clear_chat_history(self) -> bool:
        """设置里「清空对话记录」：文件里的和它脑子里刚聊过的一起清。返回文件里那份有没有清掉。"""
        ok = self.chat_store.clear()  # 先动文件：成没成有回话
        self.conversation.clear_history()  # 再忘掉接着聊用的那一段
        return ok

    def open_privacy(self) -> None:
        """隐私中心（非模态的小窗）：它本地存了你的什么、各占多大地方，想删哪一类就删哪一类。
        每次打开都重新数一遍，上次删过的不会再出现在清单里。"""
        from deskling.ui.privacy_center import PrivacyCenter

        old, self._privacy = self._privacy, None
        if old is not None:
            old.close()
        center = PrivacyCenter(
            self.home,
            on_deleted=self._on_data_deleted,
            before_delete=self._on_before_delete,
            connections=self._connections,
        )
        self._privacy = center
        center.show()
        center.raise_()
        center.activateWindow()

    def _connections(self) -> List[Tuple[str, bool, Tuple[str, ...]]]:
        """隐私中心里「它连着外面的什么」的几行：名字、开没开、它能碰你什么。
        每行只说这三样——权限的解释只此一份，在 plugins/base.py 的 PERMISSIONS 里。"""
        from deskling.plugins import PERMISSIONS

        return [
            (
                cls.display_name(),
                self.plugins.is_enabled(cls.id),
                tuple(
                    permission.title()
                    for permission in PERMISSIONS
                    if permission.id in cls.permissions
                ),
            )
            for cls in self.plugins.known
        ]

    def _on_before_delete(self, ids) -> None:
        """隐私中心正要删日志：先让出日志文件，不然前脚删掉、后脚又写出一个新的来。"""
        if "logs" in ids:
            logging_setup.release_log_files()

    def _on_data_deleted(self, ids) -> None:
        """你在隐私中心里删了哪几类：它脑子里那一份跟着没了，马上落盘一次——
        不然下一回存盘，又把删掉的写了回去。"""
        gone = list(ids)
        self.sim.forget_data(gone)
        if "chat" in gone:
            self.conversation.clear_history()
        self._persist()
        if "festivals" in gone:
            self.window.refresh_festivals()  # 屏幕上的年味、戴着的围巾也收起来
        self._home_trinkets()  # 收藏册清掉了，小窝边上摆的那几件也收走

    # ------------------------------------------------------------ 全局快捷键
    def _apply_hotkeys(self, hotkeys) -> None:
        """按设置登记全局快捷键。开关关着（默认就是关的）一个也不登记。
        没设上的（写法认不出、被别的程序占着、这个系统不支持）记下来：设置窗口问的时候给它。"""
        if not hotkeys.enabled:
            self.hotkeys.clear()
            self._hotkey_failures = {}
        else:
            self._hotkey_failures = self.hotkeys.apply(
                {
                    "come": hotkeys.come,
                    "pat": hotkeys.pat,
                    "chat": hotkeys.chat,
                    "mute": hotkeys.mute,
                    "palette": hotkeys.palette,
                }
            )
        show = getattr(self.settings, "show_hotkey_failures", None)
        if callable(show):
            # 一个都设上了也说一声：设置窗口把上一回那句「没设上」收回去
            show(dict(self._hotkey_failures))

    def _on_hotkey(self, action: str) -> None:
        """快捷键按下了：「叫它过来」「摸一下」「和它聊天」「静音」「命令面板」。
        你把它藏在托盘里的时候，先请它出来。游戏全屏、勾了「全屏时不触发」的时候
        一个都不响应——全屏里把宠物叫走、弹个窗都会把人吓一跳。"""
        if self._fullscreen_watch.active and self.config.hotkeys.ignore_fullscreen:
            return
        if not self.window.isVisible():
            self.window.set_hidden(False)
        if action == "come":
            self.come_to_cursor()
        elif action == "pat":
            self._pat_from_hotkey()
        elif action == "chat":
            self.window.toggle_chat()
        elif action == "mute":
            self.set_muted(not self.sim.muted)
        elif action == "palette":
            self.open_palette()

    def _pat_from_hotkey(self) -> None:
        """快捷键「摸一下」：落在身子中间（窗口坐标），睡着的话会摸醒，和用鼠标点一样。"""
        x, y = HOTKEY_PAT_SPOT
        self.sim.pat(x, y - self.window._bubble_extra)

    # ------------------------------------------------------------ 命令面板
    def open_palette(self) -> None:
        """命令面板：常用的事列成一列，打两个字、回车就办了。它在哪块屏上出、
        跟鼠标走。静音那一项的写法跟着此刻的状态走（静音/不静音了）。"""
        if self._palette is None:
            from deskling.ui.palette import CommandPalette

            self._palette = CommandPalette()
        muted = self.sim.muted
        commands = [
            ("come", i18n.tr("palette_come"), self.come_to_cursor),
            ("pat", i18n.tr("palette_pat"), self._pat_from_hotkey),
            ("chat", i18n.tr("palette_chat"), self.window.toggle_chat),
            ("speak", i18n.tr("menu_speak"), self.sim.speak_random),
            ("sleep", i18n.tr("palette_sleep"), lambda: self.sim.command("sleep")),
            ("walk", i18n.tr("menu_walk"), lambda: self.sim.command("walk")),
            ("dance", i18n.tr("menu_dance"), lambda: self.sim.command("dance")),
            (
                "mute",
                i18n.tr("palette_unmute" if muted else "palette_mute"),
                lambda: self.set_muted(not muted),
            ),
            ("hide", i18n.tr("palette_hide"), self._hide_from_palette),
            ("settings", i18n.tr("tray_settings"), self.open_settings),
        ]
        spot = self._palette_spot()
        if spot is None:
            return
        self._palette.open_commands(
            commands,
            i18n.tr("palette_open"),
            i18n.tr("palette_title"),
            *spot,
        )

    def _hide_from_palette(self) -> None:
        """面板里「藏一会儿」：和托盘里那句一样，从托盘找回来。"""
        self.window.set_hidden(True)

    def _palette_spot(self) -> Optional[Tuple[int, int]]:
        """面板该出的位置：鼠标所在那块屏的下沿中间（拿不到鼠标位置就 None，不出）。"""
        from PySide6.QtCore import QPoint, QRect

        pos = self._cursor_pos()
        if pos is None:
            return None
        screen = self.app.screenAt(QPoint(*pos))
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 800, 600)
        return (
            geo.center().x() - self._palette.width() // 2,
            geo.bottom() - self._palette.height() - 48,
        )

    def come_to_cursor(self) -> None:
        """快捷键「叫它过来」：鼠标在另一块屏幕上，就挪到那块屏幕去；在同一块上，就走过来。"""
        from PySide6.QtCore import QPoint

        from deskling.ui.screens import screen_of

        pos = self._cursor_pos()
        if pos is None:
            return
        screen = self.app.screenAt(QPoint(*pos))
        if screen is not None and screen is not screen_of(self.window):
            self.window.come_to_cursor_screen()
        else:
            self.sim.command("come", cursor_x=pos[0])

    def _forget_settings(self, _result: int) -> None:
        dialog, self.settings = self.settings, None
        if dialog is not None:
            dialog.deleteLater()

    def apply_settings(self, config: AppConfig, muted: bool) -> None:
        """设置窗口保存之后调用：让正在跑的这只立刻按新设置来，不用重启。"""
        from deskling.ui import fonts

        update_was_on = self.config.update.auto_check
        packs_were = self.config.packs.enabled
        lang_was = i18n.language()
        festivals_were = self.festivals.enabled
        # 先换好字号，下面重设的窗口才按新的一档来
        size_was = fonts.set_text_size(config.ui.text_size)
        self.config = config
        lang = i18n.set_language(
            config.ui.language
        )  # 换语言立刻生效：菜单每次弹出重建，托盘和右键都跟上
        self.sim.set_language(lang)  # 它嘴里的台词也跟着换
        self.window.chat.refresh_language()
        self.sim.apply_config(config)
        self.player.volume = config.sound.volume
        self.voice.enabled = config.sound.voice  # 「把它的话读出来」的开关拨一下就生效
        self.festivals.set_enabled(config.behavior.festivals_enabled)
        if self.festivals.enabled != festivals_were:
            self._on_festivals_toggled(self.festivals.enabled)
        if muted != self.sim.muted:
            self.set_muted(muted)
        self.conversation.config = config
        self.daily_lines.config = config
        self.window.apply_appearance(high_contrast=config.ui.high_contrast)  # 字号、高对比
        self.pet_home.apply(config.home)  # 小窝：有没有、放哪儿、收没收起来
        self.sync.configure(
            config.sync.enabled, config.sync.folder
        )  # 同步的开关和文件夹拨一下就生效
        for widget in self._side_windows():  # 开着的陪伴卡、收藏册、心意卡、隐私中心、衣柜也跟着换
            fonts.refresh_text(widget, size_was)
        if self._palette is not None:  # 命令面板开着的话也跟着换一遍字号
            self._palette.refresh_text_size()
        self._apply_hotkeys(config.hotkeys)
        self._sync_update_watch(config.update.auto_check, update_was_on)
        # 新打开的起来，关掉的收工；你改了它问的东西的那条从头来一遍
        self.plugins.apply(config.plugins.enabled, config.plugins.settings)
        self._sync_fullscreen_watch()  # 开关了日历伴侣：看着前台的线程跟上
        if config.packs.enabled != packs_were:
            self._apply_packs(config)
        if lang != lang_was:
            self._reload_stories()
            self.pet_home.retranslate()  # 小窝的无障碍说明也跟着换
            for widget in self._side_windows():
                retranslate = getattr(widget, "retranslate", None)
                if callable(retranslate):
                    retranslate()
            if self.tray is not None:
                self.tray.refresh_menu()  # 提示语跟着换

    def _apply_packs(self, config: AppConfig) -> None:
        """资源包的启用清单变了：重装包、重建精灵图，正在跑的这只立刻跟上。"""
        from deskling import packs
        from deskling.characters import find
        from deskling.render.sprites import rebuild_sprites

        packs.apply(self.home, config.packs.enabled)
        rebuild_sprites()
        if find(self.sim.character_id) is None:
            self.sim.set_character(None)  # 当前角色随包下线，回默认角色（会广播事件）
        self.sim.set_language(i18n.language(), force=True)  # 台词重走一遍候选链
        # 主目录节日表里写给包里配饰的那几条跟着包走（节日表只在读的时候认配饰）：重读一遍。
        # 下一拍就按新的一身画，不等下一次日常检查
        self.festivals.reload(self.home)
        self.window.refresh_outfit()
        self.player.pack_dirs = tuple(packs.sound_dirs())
        show = getattr(self.settings, "show_pack_issues", None)
        if callable(show):
            show()  # 哪个包没装全、哪一项写错了，设置窗口照实写在那个包的下面

    def _sync_update_watch(self, now: bool, was: bool) -> None:
        """自动检查更新的开关变了：开了就排一次检查，关了就取消。联网与否完全跟着设置走。"""
        if now == was:
            return
        if now:
            self._schedule_update_check()
        else:
            self._stop_update_timer()

    def _update_stamp_path(self) -> Path:
        return self.home / paths.CACHE_DIR / update.AUTO_CHECK_FILE

    def _stop_update_timer(self) -> None:
        """把排着的那一次取消掉。排着的定时器留着不取消的话，关掉开关之后它还会联网一次。"""
        timer, self._update_timer = self._update_timer, None
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def _schedule_update_check(self) -> None:
        """排下一次自动检查：离上一次问 GitHub 够 24 小时才问，从没问过（或刚打开开关）
        就等两分钟。按「上一次是什么时候问的」算，不从现在起数一天——电脑挂了好几天，
        重启多少次都只问该问的那一次。"""
        from PySide6.QtCore import QTimer

        self._stop_update_timer()
        if not self.config.update.auto_check:
            return
        last = update.read_last_attempt(self._update_stamp_path())
        delay = update.auto_check_delay(last, time.time())
        timer = QTimer(self.app)
        timer.setSingleShot(True)
        timer.timeout.connect(self._auto_update_check)
        timer.start(int(delay * 1000))
        self._update_timer = timer

    def _auto_update_check(self) -> None:
        """到点了，问一句。先记账再联网：这次成不成，今天都算问过了——断网、GitHub
        忙，都不该让它一天里反复去试。"""
        from deskling.ui.update import UpdateWorker

        self._update_timer = None  # 单次定时器，到点就没了
        if not self.config.update.auto_check:
            return  # 排着的时候你把开关关了
        stamp = self._update_stamp_path()
        now = time.time()
        if not update.auto_check_due(update.read_last_attempt(stamp), now):
            self._schedule_update_check()  # 时针动过，还没到点：按现在的时刻重排
            return
        update.write_last_attempt(stamp, now)
        worker = UpdateWorker(self.app)
        worker.done.connect(self._on_update_checked)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        self._update_worker = worker  # 引用保住，线程才不会被回收

    def _on_update_checked(self, result: object, ok: bool) -> None:
        """自动检查很安静：有新版本才在托盘菜单里多一行，其余什么都不做。
        问完了（成没成都一样）排下一次；开关已经关了就什么都不排。"""
        self._update_worker = None
        if ok and result.has_update:
            if self.tray is not None:
                self.tray.set_update_available(result.latest, result.url)
        elif not ok:
            log.info("自动检查更新失败: %s", result)
        if self.config.update.auto_check:
            self._schedule_update_check()

    def _walk_in(self, now: Optional[float] = None) -> None:
        """走到屏幕上。过节的话，见面第一句换成节日的那句——它一天只说一次，
        所以说过了就记着落盘，同一天重启不再说第二遍。表里写了几句就轮着说：
        今年第一句，明年第二句，说过的不再从头来。没有节、但今天是月纪念日
        （领养日起每个月的同一天，``behavior/anniversary.py``），就换成那句；
        节日优先，纪念日不跟节日挤。"""
        now = time.time() if now is None else now
        fest = self.festivals.take_greeting(now)
        if fest is not None:
            self.sim.progress_dirty = True
        greeting = (
            self.festivals.greeting_line(
                fest, i18n.language(), bond_level=self.sim.bond.level.level
            )
            if fest is not None
            else None
        )
        if greeting is None:
            greeting = self.sim.anniversary_greeting(now) or None
        self.sim.begin_entrance(self._start_bounds, now=now, greeting=greeting)

    def run(self, smoke_ms: Optional[int] = None) -> int:
        import threading

        self._walk_in()
        self.window.start()
        self.pet_home.sync()  # 桌宠露面了：养着小窝的话把它也摆出来，不等下一拍
        if self.tray is not None:
            self.tray.show()
        self.sim.call()  # 见面打个招呼
        # 后台预合成呼噜声缓存，首次长按摸头时不卡顿
        if smoke_ms is None:
            threading.Thread(target=self.player.prepare_purr, daemon=True).start()
        self.app.aboutToQuit.connect(self._on_quit)
        if self.tray is not None:
            self.app.aboutToQuit.connect(self.tray.hide)  # 不然图标会留在菜单栏里
        if smoke_ms is not None:
            self._smoke_font_report()
            self._schedule_smoke(smoke_ms)
        if smoke_ms is not None:
            print("[smoke] exec begin", flush=True)
        code = self.app.exec()
        if smoke_ms is not None:
            print("[smoke] exec end", flush=True)
        if smoke_ms is not None:
            from deskling.ui import choice_bubble, decor_window, home, npc_window, pet_window

            errors = pet_window.guard_errors()
            for mod in (choice_bubble, decor_window, home, npc_window):
                errors += [(f"{mod.__name__}.{where}", exc) for where, exc in mod.guard_errors()]
            for where, exc in errors[:5]:
                log.error("冒烟测试期间 %s 出错: %s", where, exc)
            return 1 if errors else 0
        return code

    def _on_quit(self) -> None:
        self._stop_update_timer()
        self._fullscreen_watch.stop()  # 全屏那条看着的线程先走
        self.plugins.stop()  # 开着的集成收工（卡着的不等）
        self.hotkeys.clear()  # 全局快捷键是向系统借的，走之前还回去
        worker, self._update_worker = self._update_worker, None
        if worker is not None:
            # 还在问 GitHub 的话等它问完：线程跑着的时候进程退出，Qt 会报错。
            # 已经问完、对象也销毁了的话 wait 会抛 RuntimeError，那种情况本来就没什么可等的。
            with contextlib.suppress(RuntimeError):
                worker.wait(int((update.TIMEOUT_SEC + 2) * 1000))
        self.player.purr(0.0)
        # 领养的小窗还开着：收走，没办完也算办过（这一场每次安装只来一回）。名字、性子都没挑，
        # 所以这里只落那个记号
        if self._adoption is not None:
            self._dismiss("_adoption")
            if not self.state.introduced:
                self.state.introduced = True
                self._persist()
        self._dismiss("_rename")
        if self.sim.progress_dirty:
            self.sim.progress_dirty = False
            self._persist()
        self.conversation.shutdown()

    def _smoke_font_report(self) -> None:
        """冒烟开跑前把字体情况打出来：字体族多少、界面字体解析到哪个替身、
        量一句中文的宽要多久。排查字体精简的环境（无头 CI）上的卡顿用。"""
        import time as _time

        from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetrics

        from deskling.ui import fonts

        try:
            fams = QFontDatabase.families()
            zh = [
                f
                for f in fams
                if any(k in f for k in ("PingFang", "Heiti", "Songti", "CJK", "Hiragino"))
            ]
            family = fonts.ui_family()
            font = QFont(family, 12)
            info = QFontInfo(font)
            t0 = _time.monotonic()
            adv = QFontMetrics(font).horizontalAdvance("你好，世界")
            took = (_time.monotonic() - t0) * 1000
            print(
                f"[smoke] 字体族 {len(fams)} 个；中文族 {len(zh)} 个（{zh[:6]}）；"
                f"ui_family={family!r} 解析为 {info.family()!r} exact={info.exactMatch()}；"
                f"量宽 {adv}px 耗时 {took:.1f}ms",
                flush=True,
            )
            # 画「福」的几个变体逐步计时：默认字体、福字候选、完整倒福贴纸。
            # 哪个变体过不去，CI 日志一眼可见。
            from PySide6.QtCore import QRectF, Qt
            from PySide6.QtGui import QImage, QPainter

            from deskling.render import decor

            img = QImage(120, 120, QImage.Format.Format_ARGB32_Premultiplied)

            def paint(label, fn):
                print(f"[smoke] paint {label}", flush=True)
                t = _time.monotonic()
                img.fill(Qt.GlobalColor.transparent)
                p = QPainter(img)
                try:
                    fn(p)
                finally:
                    p.end()
                print(
                    f"[smoke] paint {label} took {(_time.monotonic() - t) * 1000:.1f}ms", flush=True
                )

            paint(
                "default-font", lambda p: p.drawText(QRectF(10, 10, 100, 100), Qt.AlignCenter, "福")
            )
            paint("fu-font", lambda p: decor._paint_fu_character(p, 100.0))
            paint("fu-inverted", lambda p: decor.draw_fu(p, 60.0, 60.0, 100.0, inverted=True))
            picked = decor.fu_candidate_families()
            print(f"[smoke] 福字候选保留 {len(picked)} 个：{picked}", flush=True)
        except Exception as exc:  # noqa: BLE001 - 诊断打点，坏了也不挡冒烟
            print(f"[smoke] 字体报告失败: {exc!r}", flush=True)

    def _schedule_smoke(self, total_ms: int) -> None:
        """按比例安排一串互动：摸、跳舞、拎起松手、睡觉摸醒、换角色换形态，
        再把专注、番茄钟、配角、选项、节日小物、右键菜单、小窝各走一遍；喂它一口，
        收藏册、心意卡、隐私中心、衣柜、领养和改名的小窗各建出来画一遍。

        设置窗口和托盘也各走一遍，确认打包之后它们还能建出来。设置窗口只打开再取消，
        不会写任何东西，更不会碰系统里的开机自启；节日模式的开关要写配置文件，所以冒烟里不碰它。
        """
        from PySide6.QtCore import QPoint, QTimer

        from deskling.characters import registered

        def at(fraction, fn):
            # 回调里出的异常只会进日志，不会改变退出码。这里记下来，冒烟测试才真的能发现。
            def guarded():
                name = getattr(fn, "__name__", fn)
                # 逐动作打点：冒烟卡在哪儿，CI 日志一眼可见（stdout 直通流水线日志）
                print(f"[smoke] {name} begin", flush=True)
                try:
                    fn()
                except Exception as exc:  # noqa: BLE001 - 冒烟测试就是要把失败带出去
                    from deskling.ui import pet_window

                    pet_window._GUARD_ERRORS.append(
                        (f"冒烟 {getattr(fn, '__name__', fn)}", repr(exc))
                    )
                finally:
                    print(f"[smoke] {name} end", flush=True)

            QTimer.singleShot(int(total_ms * fraction), guarded)

        def mark_step(name):
            # 冒烟日志的细分打点：卡在哪个小窗上，CI 日志一眼可见
            print(f"[smoke] {name}", flush=True)

        def drag():
            sim = self.sim
            sim.pick_up()
            for i in range(1, 6):
                sim.drag_to(sim.x - 12 * i, sim.y - 30 * i)
            sim.drop()

        def open_and_cancel_settings():
            self.open_settings()
            self.settings.grab()  # 逼它真的画一遍
            self.settings.reject()

        def tray_roundtrip():
            if self.tray is None:
                return
            self.tray._rebuild_menu()
            self.tray.set_awake(False)
            self.tray.set_awake(True)
            self.tray.set_focus(True)
            self.tray.set_focus(False)
            self.tray.set_pomodoro(True, 1500)
            self.tray.set_pomodoro(False)
            self.tray.set_festivals(False)
            self.tray.set_festivals(True)
            self.tray._rebuild_menu()
            self.tray.hide()

        def stage_roundtrip():
            # 配角上场说句话、脚下冒出两个选项、角落摆上灯笼：只看它们建不建得出来、画不画得出
            def mark(step):
                print(f"[smoke] stage {step}", flush=True)

            window = self.window
            mark("npc_enter")
            window.npc_enter("snail")
            mark("npc_say")
            window.npc_say("snail", "我是慢慢，来送信")
            mark("npc_grab")
            window.npc.grab()
            mark("choice_offer")
            window.choice.offer(
                QPoint(window.x() + window.width() // 2, window.y() + window.height() - 10),
                [("a", "你留着写"), ("b", "折成星星")],
            )
            mark("choice_grab")
            window.choice.grab()
            for deco, kind in ((window.decor, "lantern"), (window.fu, "fu_sticker")):
                mark(f"decor_{kind}")
                deco.show_decor(kind, self.window.screen_rect())
                mark(f"decor_{kind}_grab")
                deco.grab()

        def stage_off():
            self.window.choice.cancel()
            self.window.npc_exit("snail")
            self.window.decor.hide_decor()
            self.window.fu.hide_decor()

        def menu_roundtrip():
            # 右键菜单整个搭一遍再画出来（不弹出）：口袋、喂它吃点东西、专注、番茄钟这几项都在
            mark_step("menu_build")
            builder = self.window.menu_builder()
            menu = builder.build(self.window, self.sim.character, self.sim.variant, self.sim.muted)
            mark_step("menu_grab")
            menu.grab()
            menu.deleteLater()

        def home_roundtrip():
            # 小窝摆出来画一遍、它自己的右键菜单搭一遍，再按用户的设置收回去（冒烟不改配置）
            self.pet_home.apply(replace(self.config.home, enabled=True))
            self.pet_home.grab()
            menu = self.pet_home.build_menu()
            menu.grab()
            menu.deleteLater()
            self.pet_home.apply(self.config.home)

        def extras_roundtrip():
            # 喂它一口；能喂的东西、此刻才有的几样各问一遍；收藏册、心意卡、隐私中心建出来画一遍再关
            mark_step("feed")
            foods = self.feed_items()
            if foods:
                self.feed(foods[0][0], foods[0][2] if len(foods[0]) > 2 else "")
            mark_step("extra_items")
            self.extra_items()
            self._dream_for(())
            mark_step("collection")
            self.show_collection()
            self._collection.grab()
            self._collection.close()
            # 衣柜：戴上、摘下各来一下，窗口建出来画一遍；挑过的马上落盘
            mark_step("wardrobe")
            self.show_wardrobe()
            self._wardrobe.grab()
            self.sim.wear("head", "santa_hat")
            self.sim.take_off("head")
            self._wardrobe.close()
            mark_step("note_card")
            self.show_note_card()
            self._note_card.grab()
            self._note_card.close()
            mark_step("privacy")
            self.open_privacy()
            self._privacy.grab()
            self._privacy.close()
            # 领养、改名的小窗各建出来翻一遍、画一遍再关（不接回调，什么都不改）
            from deskling.ui.onboarding import AdoptionDialog, RenameDialog

            look = lambda: (self.sim.character_id, self.sim.variant)  # noqa: E731
            adoption = AdoptionDialog(pick=lambda cid, vid: True, look=look, anchor=self._anchor)
            adoption.show()
            adoption.grab()
            adoption.next()
            adoption.grab()
            adoption.next()
            adoption.grab()
            adoption.close()
            rename = RenameDialog(name=self.state.name, look=look, anchor=self._anchor)
            rename.show()
            rename.grab()
            rename.close()

        last = registered()[-1]
        at(0.02, open_and_cancel_settings)
        at(0.04, tray_roundtrip)
        at(0.06, lambda: self.window.set_hidden(True))
        at(0.08, lambda: self.window.set_hidden(False))
        at(0.10, lambda: self.sim.pat(66, 90))
        at(0.18, lambda: self.sim.command("dance"))
        at(0.30, drag)
        at(0.45, lambda: self.sim.manual_sleep())
        at(0.55, lambda: self.sim.pat(66, 90))
        at(0.65, lambda: self.sim.command("come", cursor_x=self.sim.x - 200))
        at(0.72, lambda: self.sim.set_muted(not self.sim.muted))
        at(0.78, lambda: self.sim.set_character(last.id))
        at(0.84, lambda: self.sim.set_variant(last.variant_ids[0]))
        at(0.60, stage_roundtrip)
        at(0.62, menu_roundtrip)
        at(0.63, extras_roundtrip)
        at(0.635, home_roundtrip)
        at(0.64, stage_off)
        at(0.84, lambda: self.set_focus(True))
        at(0.88, lambda: self.set_focus(False))
        at(0.90, lambda: self.sim.speak_random())
        at(0.91, self.toggle_pomodoro)
        at(0.94, self.toggle_pomodoro)
        at(1.0, self.app.quit)


def run_pet(home: Path, config: AppConfig, args: argparse.Namespace) -> int:
    lock = SingleInstance(home / paths.LOCK_FILE)
    if not lock.acquire():
        log.info("%s 已经在运行（主目录 %s），本次退出", APP_NAME, home)
        print(f"{APP_NAME} 已经在运行了")
        return 0
    try:
        pet = PetApp(home, config, character=args.character, silent=args.smoke_test is not None)
        return pet.run(args.smoke_test)
    finally:
        lock.release()


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    args = _parse_args(argv)
    try:
        if args.preview is not None:
            return run_preview(args.preview)  # 只出图，不碰主目录
        if args.home:
            os.environ[paths.ENV_HOME] = str(Path(args.home).expanduser())
        home = paths.app_home()
        prepare_home(home)
        log_path = logging_setup.setup_logging(home / paths.LOGS_DIR, debug=args.debug)
        logging_setup.install_excepthook()
        config = load_config(home)
        if args.check:
            return run_check(home, config)
        log.info("%s %s 启动；主目录 %s；日志 %s", APP_NAME, VERSION, home, log_path)
        return run_pet(home, config, args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

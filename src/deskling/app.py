"""进程入口：解析参数、准备主目录和日志、保证单实例，然后把各层装配起来。

    python -m deskling                     启动桌宠
    python -m deskling --preview [图]      渲染全部动画帧到对照图后退出
    python -m deskling --check             输出环境诊断后退出（报 bug 时附上）
    python -m deskling --home 路径         指定主目录（便携 / 多开 / 测试）

需要 Qt 的导入都放在函数里面，这样 --version 和 --check 不用先起 QApplication。
"""

from __future__ import annotations

import argparse
import logging
import os
import platform as _system
import sys
from pathlib import Path
from typing import List, Optional

from deskling import APP_NAME, VERSION
from deskling import platform as pet_platform
from deskling.core import events, i18n, logging_setup, paths
from deskling.core.config import AppConfig, load_config

log = logging.getLogger(__name__)

DEFAULT_PREVIEW = "build/preview.png"
CHECK_REPORT = "check-report.txt"  # 打包版跑 --check 时，诊断报告写在这里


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
    else:
        lines.append("存档: 还没有（第一次运行时创建）")

    player = SoundPlayer(
        home / "sounds",
        paths.resource("sounds"),
        home / paths.CACHE_DIR / "sounds",
        pack_dirs=packs.sound_dirs(),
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

    from deskling.render.sheet import render_sheet

    app = QApplication.instance() or QApplication([])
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
        from deskling.audio import SoundPlayer
        from deskling.behavior.festivals import FestivalEngine
        from deskling.behavior.idle_actions import IdleActionScheduler
        from deskling.behavior.lines import LineBook
        from deskling.behavior.signals import OwnerSignals
        from deskling.behavior.sim import Bounds, PetSim
        from deskling.behavior.story import StoryPlayer, load_stories
        from deskling.ui.pet_window import PetWindow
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
        from deskling import packs

        # 资源包要在存档读出来之前装好，存档里的包角色才被认得。坏包在这里
        # 只会留下一行日志，不影响启动。
        packs.apply(self.home, self.config.packs.enabled)
        store = state_store.StateStore(home / paths.STATE_FILE)
        self.store = store
        self.state = state = store.load()
        if character:
            state.character = character
        if not store.exists() or not state.adopted_at:
            # 记下领养时间。从旧版迁移来的存档没有这个字段，用文件创建时间估计
            store.save(state, adopted=state_store.file_time(store.path))

        linebook = LineBook(home / paths.LINES_DIR)
        self.bus = events.EventBus()
        self.festivals = FestivalEngine(enabled=config.behavior.festivals_enabled, home=self.home)
        self.signals = OwnerSignals(away_sec=config.sleep.idle_sleep_sec or 300.0)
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
        )
        self.sim.adopted_at = state.adopted_at
        player = SoundPlayer(
            home / "sounds",
            paths.resource("sounds"),
            home / paths.CACHE_DIR / "sounds",
            play=(lambda path: True) if silent else None,
            loop=(lambda path: True) if silent else None,
            stop=(lambda: None) if silent else None,
            pack_dirs=packs.sound_dirs(),
        )  # 冒烟模式不出声
        self.player = player
        self.conversation = Conversation(
            config,
            role_name=lambda: self.sim.character.role_name(self.sim.variant),
            persona=lambda: self.sim.character.persona,
            context=self._chat_context,
        )
        self.daily_lines = DailyLinesService(home, config)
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
        )

        import time as _time

        self.window = PetWindow(
            self.sim,
            player,
            idle_fn=pet_platform.idle_seconds,
            persist=self._persist,
            conversation=self.conversation,
            upkeep=upkeep,
            open_settings=self.open_settings,
            idle_actions=IdleActionScheduler(),
            accessory_for=lambda: self.festivals.accessory(_time.time()),
            effect_for=lambda: self.festivals.effect(_time.time()),
            show_companion_card=self.show_companion_card,
        )
        self.sim.attach_sink(self.window)
        self.settings: Optional[object] = None
        self._card_dialog: Optional[object] = None
        self._update_timer = None
        self._update_worker = None
        self.tray = self._build_tray()
        if config.update.auto_check:
            self._sync_update_watch(True, False)

        # 主人回来时检查有没有「return」时刻的剧情
        self.bus.subscribe("pet.owner_back", self._on_owner_back)

        screen = self.app.primaryScreen()
        rect = screen.availableGeometry() if screen is not None else QRect(0, 0, 800, 600)
        self._start_bounds = Bounds.from_rect(rect)
        self.sim.place_at(rect.right() - 10, rect.bottom() + 1)  # 从屏幕最右边起步
        self.window.move(*PetWindow._window_pos_for_feet(self.sim.x, self.sim.y))

    def _chat_context(self) -> str:
        """拼给 AI 对话的当前处境：对主人的称呼 + 此刻的心情。"""
        lang = i18n.language()
        addr = self.sim.bond.level.address(lang)
        mood = self.sim.mood_prompt()
        if lang.startswith("en"):
            return f"Call the user '{addr}'. {mood}"
        return f"称呼用户为「{addr}」。{mood}"

    def _on_owner_back(self, event) -> None:
        beat = self.sim.story_due("return", event.at)
        if beat is not None:
            self.sim.start_scene(beat, event.at)

    def show_companion_card(self) -> None:
        """打开陪伴卡窗口（非模态）。"""
        import time as _time

        from deskling.ui.companion_card import CompanionCardDialog

        old = self._card_dialog
        if old is not None:
            old.close()
        lang = i18n.language()
        pet_name = self.sim.character.variant(self.sim.variant).display(lang)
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
        if self.sim.story is not None and self.sim.story.has_progress():
            self.state.story = self.sim.story.progress()
        self.store.save(self.state)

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
            )
            self.settings.finished.connect(self._forget_settings)
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    def _forget_settings(self, _result: int) -> None:
        dialog, self.settings = self.settings, None
        if dialog is not None:
            dialog.deleteLater()

    def apply_settings(self, config: AppConfig, muted: bool) -> None:
        """设置窗口保存之后调用：让正在跑的这只立刻按新设置来，不用重启。"""
        update_was_on = self.config.update.auto_check
        packs_were = self.config.packs.enabled
        self.config = config
        lang = i18n.set_language(
            config.ui.language
        )  # 换语言立刻生效：菜单每次弹出重建，托盘和右键都跟上
        self.sim.set_language(lang)  # 它嘴里的台词也跟着换
        self.window.chat.refresh_language()
        self.sim.apply_config(config)
        self.festivals.set_enabled(config.behavior.festivals_enabled)
        if muted != self.sim.muted:
            self.set_muted(muted)
        self.conversation.config = config
        self.daily_lines.config = config
        self._sync_update_watch(config.update.auto_check, update_was_on)
        if config.packs.enabled != packs_were:
            self._apply_packs(config)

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
        self.player.pack_dirs = tuple(packs.sound_dirs())

    def _sync_update_watch(self, now: bool, was: bool) -> None:
        """自动检查更新的开关变了：开了就挂上定时器（启动稍后查一次，之后每
        24 小时一次）；关了就停。联网与否完全跟着设置走。"""
        if now == was:
            return
        from PySide6.QtCore import QTimer

        if now:
            QTimer.singleShot(120_000, self._auto_update_check)
            if self._update_timer is None:
                timer = QTimer(self.app)
                timer.setInterval(24 * 3600 * 1000)
                timer.timeout.connect(self._auto_update_check)
                timer.start()
                self._update_timer = timer
        elif self._update_timer is not None:
            self._update_timer.stop()
            self._update_timer = None

    def _auto_update_check(self) -> None:
        from deskling.ui.update import UpdateWorker

        worker = UpdateWorker(self.app)
        worker.done.connect(self._on_update_checked)
        worker.start()
        self._update_worker = worker  # 引用保住，线程才不会被回收

    def _on_update_checked(self, result: object, ok: bool) -> None:
        """自动检查很安静：有新版本才在托盘菜单里多一行，其余什么都不做。"""
        if ok and result.has_update:
            if self.tray is not None:
                self.tray.set_update_available(result.latest, result.url)
        elif not ok:
            log.info("自动检查更新失败: %s", result)

    def run(self, smoke_ms: Optional[int] = None) -> int:
        import threading
        import time as _time

        now = _time.time()
        fest = self.festivals.take_greeting(now)
        fest_greeting = fest.lines_for(i18n.language())[0] if fest is not None else None
        self.sim.begin_entrance(self._start_bounds, now=now, greeting=fest_greeting)
        self.window.start()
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
            self._schedule_smoke(smoke_ms)
        code = self.app.exec()
        if smoke_ms is not None:
            from deskling.ui import pet_window

            errors = pet_window.guard_errors()
            for where, exc in errors[:5]:
                log.error("冒烟测试期间 %s 出错: %s", where, exc)
            return 1 if errors else 0
        return code

    def _on_quit(self) -> None:
        self.player.purr(0.0)
        if self.sim.progress_dirty:
            self.sim.progress_dirty = False
            self._persist()
        self.conversation.shutdown()

    def _schedule_smoke(self, total_ms: int) -> None:
        """按比例安排一串互动：摸、跳舞、拎起松手、睡觉摸醒、换角色换形态。

        设置窗口和托盘也各走一遍，确认打包之后它们还能建出来。设置窗口只打开再取消，
        不会写任何东西，更不会碰系统里的开机自启。
        """
        from PySide6.QtCore import QTimer

        from deskling.characters import registered

        def at(fraction, fn):
            # 回调里出的异常只会进日志，不会改变退出码。这里记下来，冒烟测试才真的能发现。
            def guarded():
                try:
                    fn()
                except Exception as exc:  # noqa: BLE001 - 冒烟测试就是要把失败带出去
                    from deskling.ui import pet_window

                    pet_window._GUARD_ERRORS.append(
                        (f"冒烟 {getattr(fn, '__name__', fn)}", repr(exc))
                    )

            QTimer.singleShot(int(total_ms * fraction), guarded)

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
            self.tray.hide()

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
        at(0.90, lambda: self.sim.speak_random())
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

"""入口：命令行、主目录准备、诊断输出、完整应用的冒烟流程、单实例。

每个测试都用自己的临时主目录。
"""

import os
import time

import pytest

from deskling import VERSION, app
from deskling import platform as pet_platform
from deskling.core import config as config_module
from deskling.core import paths
from deskling.core.config import config_from_dict
from deskling.ui import pet_window


# ---------------------------------------------------------------- 命令行
def test_version_flag_exits_cleanly(capsys):
    with pytest.raises(SystemExit) as info:
        app.main(["--version"])
    assert info.value.code == 0
    assert VERSION in capsys.readouterr().out


def test_home_flag_beats_the_environment_variable(tmp_path, monkeypatch, home):
    other = tmp_path / "other-home"
    monkeypatch.setenv(paths.ENV_HOME, str(home))
    assert app.main(["--home", str(other), "--check"]) == 0
    assert other.is_dir()


def test_preview_writes_a_sheet_and_never_touches_the_home(tmp_path, monkeypatch, capsys):
    home = tmp_path / "must-not-be-created"
    monkeypatch.setenv(paths.ENV_HOME, str(home))
    out = tmp_path / "build" / "preview.png"
    assert app.main(["--preview", str(out)]) == 0
    assert out.is_file() and out.stat().st_size > 1000
    assert "preview ->" in capsys.readouterr().out
    assert not home.exists()  # 只出图，不建主目录、不迁移


def test_preview_defaults_to_build_directory(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_HOME, str(tmp_path / "unused"))
    monkeypatch.chdir(tmp_path)
    assert app.main(["--preview"]) == 0
    assert (tmp_path / app.DEFAULT_PREVIEW).is_file()


def test_check_prints_diagnostics_without_leaking_the_key(home, monkeypatch, capsys):
    secret = "sk-super-secret-key-7788"
    monkeypatch.setenv("DESKLING_API_KEY", secret)
    (home / paths.STATE_FILE).write_text('{"species": "cat", "sex": "f"}', encoding="utf-8")
    assert app.main(["--check"]) == 0
    text = capsys.readouterr().out
    for fragment in (
        VERSION,
        "主目录",
        "AI: 已配置",
        "****7788",
        "叫声",
        "日志",
        "cat",
    ):
        assert fragment in text, fragment
    assert secret not in text  # Key 只露最后四位
    assert not (home / paths.LOCK_FILE).exists()  # 诊断不启动桌宠


def test_check_reports_a_broken_config_file(home, capsys):
    (home / paths.CONFIG_FILE).write_text('{"model": "m"} 比', encoding="utf-8")
    app.main(["--check"])
    assert "无法解析" in capsys.readouterr().out


# ---------------------------------------------------------------- 主目录
def test_prepare_home_migrates_old_files_and_creates_the_folder(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    (old / paths.STATE_FILE).write_text(
        '{"species": "duck", "sex": "m", "muted": false}', encoding="utf-8"
    )
    monkeypatch.setattr(paths, "legacy_home", lambda: old)
    app.prepare_home(new)
    assert new.is_dir() and (new / paths.STATE_FILE).is_file()


# ---------------------------------------------------------------- 完整应用
@pytest.fixture
def silent_app(home, monkeypatch):
    """不出声的完整应用。否则测试和 CI 里会真的喵出来。"""
    monkeypatch.setattr("deskling.platform.play_file", lambda path, volume=1.0: True)
    # 屏幕一律当「亮着、没锁」：这台机器跑测试的时候锁没锁，不该影响结果
    monkeypatch.setattr(pet_platform, "screen_locked", lambda: False)
    monkeypatch.setattr(pet_platform, "screen_off", lambda: False)
    pet_window._GUARD_ERRORS.clear()

    def build(**kwargs):
        return app.PetApp(home, config_from_dict({}, env={}), silent=True, **kwargs)

    return build


def test_full_app_runs_a_whole_interaction_sequence_cleanly(silent_app, qapp, home):
    pet = silent_app()
    try:
        assert pet.run(smoke_ms=2500) == 0
    finally:
        pet_window._GUARD_ERRORS.clear()
    assert (home / paths.STATE_FILE).is_file()  # 领养时间被记下来了
    saved = pet.store.load()
    assert saved.adopted_at


def test_first_run_records_the_adoption_time(silent_app, home):
    pet = silent_app()
    pet.window.stop()
    assert pet.state.adopted_at  # 第一次运行就记下领养时间
    assert (pet.state.character, pet.state.variant) == ("duck", "f")
    assert pet.store.load() == pet.state  # 并且已经落盘


def test_starting_character_override(silent_app):
    pet = silent_app(character="duck")
    pet.window.stop()
    assert pet.sim.character_id == "duck"


def test_menu_actions_are_persisted(silent_app, home):
    pet = silent_app()
    pet.window.stop()
    window = pet.window
    window.sim.set_character("duck", now=1.0)
    window._persist()
    window.sim.set_muted(True, now=1.0)
    window._persist()
    saved = pet.store.load()
    assert (saved.character, saved.variant, saved.muted) == ("duck", "f", True)


def test_tray_is_built_and_follows_the_pet(silent_app, monkeypatch):
    """有托盘时把它建出来：头像拿的是角色 id（不是角色对象），换角色跟着换。

    打包版的冒烟测试在 macOS 上真的有托盘；开发机的测试环境没有，
    所以这里手动把「有托盘」这个前提补上。传错对象会在构造图标时炸掉。
    """
    from PySide6.QtWidgets import QSystemTrayIcon

    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    pet = silent_app()
    pet.window.stop()
    assert pet.tray is not None
    assert pet.tray._character == pet.sim.character_id
    pet.sim.set_character("cat", now=1.0)
    assert pet.tray._character == "cat"
    pet.sim.set_variant("m", now=1.0)
    assert pet.tray._variant == "m"


def test_second_instance_in_the_same_home_exits_without_starting(home, qapp, capsys):
    lock = app.SingleInstance(home / paths.LOCK_FILE)
    assert lock.acquire()
    try:
        assert app.run_pet(home, config_from_dict({}, env={}), app._parse_args([])) == 0
    finally:
        lock.release()
    assert "已经在运行" in capsys.readouterr().out
    assert not (home / paths.STATE_FILE).exists()  # 没有走到启动那一步


def test_lock_is_released_after_the_app_exits(home, qapp, monkeypatch):
    monkeypatch.setattr("deskling.platform.play_file", lambda path, volume=1.0: True)
    assert (
        app.run_pet(home, config_from_dict({}, env={}), app._parse_args(["--smoke-test", "600"]))
        == 0
    )
    again = app.SingleInstance(home / paths.LOCK_FILE)  # 退出后锁必须放开
    assert again.acquire()
    again.release()


# ---------------------------------------------------------------- 出错兜底
def test_a_crash_inside_the_animation_loop_is_logged_and_survived(qapp, home, monkeypatch, caplog):
    from deskling.audio import SoundPlayer
    from deskling.behavior.sim import PetSim
    from deskling.ui.pet_window import PetWindow

    sim = PetSim("cat", "f")
    window = PetWindow(sim, SoundPlayer(play=lambda path, volume=1.0: True))

    def boom(*args, **kwargs):
        raise RuntimeError("这一拍炸了")

    monkeypatch.setattr(sim, "step", boom)
    pet_window._GUARD_ERRORS.clear()
    try:
        window.tick()  # 不向外抛
        window.tick()
        assert len(pet_window.guard_errors()) == 2
        assert "这一拍炸了" in caplog.text
    finally:
        pet_window._GUARD_ERRORS.clear()
        window.stop()
        window.close()


def test_uncaught_exceptions_go_to_the_log(home, caplog):
    from deskling.core import logging_setup

    logging_setup.setup_logging(None, console=True)
    logging_setup.install_excepthook()
    try:
        app.sys.excepthook(RuntimeError, RuntimeError("没接住"), None)
        assert "没接住" in caplog.text
    finally:
        app.sys.excepthook = app.sys.__excepthook__


# ---------------------------------------------------------------- 上一句回答
def test_murmurs_do_not_overwrite_the_last_reply(qapp):
    """AI 答完话它又随机叫了一声：「上一句回答」还得指那句回答。"""
    from deskling.ai.chat import Conversation
    from deskling.audio import SoundPlayer
    from deskling.behavior.sim import PetSim
    from deskling.core.config import config_from_dict
    from deskling.ui.pet_window import PetWindow

    conversation = Conversation(config_from_dict({}, env={}), role_name=lambda: "猫")
    window = PetWindow(
        PetSim("cat", "f"),
        SoundPlayer(play=lambda path, volume=1.0: True),
        conversation=conversation,
    )
    try:
        window._on_reply("《我长大了》 星期天中午……", "none")
        window.say("键盘今天有点凉")  # 它中间自己叫了一句
        assert window.bubble == "键盘今天有点凉"  # 气泡照常显示新话
        assert window._last_reply == "《我长大了》 星期天中午……"  # 回答不被覆盖
    finally:
        window.stop()
        window.close()


def test_guard_only_logs_once_per_minute(caplog):
    import logging

    from deskling.ui.pet_window import _guarded

    calls = []

    class Thing:
        @_guarded(min_interval=60.0)
        def flaky(self):
            calls.append(1)
            raise ValueError("总是失败")

    pet_window._GUARD_ERRORS.clear()
    thing = Thing()
    for _ in range(5):
        thing.flaky()
    assert len(calls) == 5  # 每次都照常执行
    logged = [r for r in caplog.records if r.levelno == logging.ERROR and r.exc_info]
    assert len(logged) == 1  # 但只记一次
    assert "总是失败" in str(logged[0].exc_info[1])
    assert len(pet_window.guard_errors()) == 5  # 每次都留了底
    pet_window._GUARD_ERRORS.clear()


def test_describe_never_shows_the_whole_key(home, monkeypatch):
    monkeypatch.setenv("DESKLING_API_KEY", "sk-abcdefghijklmnopqrstuvwxyz")
    text = app.describe(home, config_module.load_config(home))
    assert "****wxyz" in text and "abcdefghijklmnopqrstuvwxyz" not in text


def test_module_level_import_does_not_need_qapplication():
    """--version / --check 不能因为没起 QApplication 就失败。"""
    import subprocess
    import sys

    from conftest import ROOT

    code = (
        "import deskling.app, deskling.core.config, deskling.core.paths; "
        "from deskling.core import events, logging_setup; print('ok')"
    )
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT / "src"),
        DESKLING_HOME=os.environ["DESKLING_HOME"],
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr


# ---------------------------------------------------------------- 设置、托盘、开机自启
def test_settings_save_is_applied_to_the_running_pet(
    silent_app, home, clean_env, autostart, monkeypatch
):
    import json

    monkeypatch.setattr(pet_platform, "open_file", lambda path: True)
    pet = silent_app()
    pet.window.stop()
    assert pet.config.sleep.idle_sleep_sec == 300

    pet.open_settings()
    dialog = pet.settings
    assert dialog is not None and dialog.autostart.isChecked() is False
    dialog.idle_sleep.setValue(0)
    dialog.call_interval.setValue(777)
    dialog.sound.setChecked(False)  # 静音
    from PySide6.QtWidgets import QApplication

    deadline = time.monotonic() + 2.0
    while dialog._save_timer.isActive() and time.monotonic() < deadline:
        QApplication.processEvents()
    dialog.close()
    pet.settings = None  # 关掉之后不留着旧窗口（app 里由 finished 信号负责）
    assert pet.config.sleep.idle_sleep_sec == 0  # 正在跑的这只立刻按新设置来
    assert pet.config.behavior.random_call_interval == 777
    assert pet.conversation.config is pet.config
    assert pet.daily_lines.config is pet.config
    assert pet.sim.muted is True and pet.store.load().muted is True
    data = json.loads((home / paths.CONFIG_FILE).read_text(encoding="utf-8"))
    assert data["sleep"]["idle_sleep_sec"] == 0
    assert autostart["calls"] == []  # 没动那个勾，就不碰系统


def test_cancelling_settings_changes_nothing(silent_app, home, autostart, monkeypatch):
    monkeypatch.setattr(pet_platform, "open_file", lambda path: True)
    pet = silent_app()
    pet.window.stop()
    pet.open_settings()
    pet.settings.idle_sleep.setValue(0)
    pet.settings.reject()
    assert not (home / paths.CONFIG_FILE).exists()
    assert pet.config.sleep.idle_sleep_sec == 300
    pet.open_settings()  # 取消之后还能再开
    assert pet.settings is not None
    pet.settings.reject()


def test_startup_never_touches_autostart(silent_app, monkeypatch):
    """开机自启只在用户点了保存、并且改了那个勾的时候才会动。"""
    monkeypatch.setattr(
        pet_platform, "set_autostart", lambda on: pytest.fail("启动时不该碰开机自启")
    )
    pet = silent_app()
    pet.window.stop()
    pet.open_settings()
    pet.settings.idle_sleep.setValue(1)
    pet.settings.accept()


def test_pet_can_be_hidden_and_brought_back(silent_app, qapp):
    pet = silent_app()
    try:
        pet.window.start()
        assert pet.window.isVisible() and pet.window.anim_timer.isActive()
        pet.window.set_hidden(True)  # 「先藏一会儿」
        assert not pet.window.isVisible() and not pet.window.anim_timer.isActive()
        pet.window.set_hidden(False)
        assert pet.window.isVisible() and pet.window.anim_timer.isActive()
    finally:
        pet.window.stop()
        pet.window.close()


def test_tray_is_skipped_when_the_system_has_none(silent_app):
    """offscreen 下没有托盘。没有托盘时一切照常，只是少了那个图标。"""
    pet = silent_app()
    pet.window.stop()
    assert pet.tray is None
    assert pet.run(smoke_ms=900) == 0


def test_describe_reports_autostart(home, clean_env, monkeypatch):
    monkeypatch.setattr(pet_platform, "autostart_supported", lambda: True)
    monkeypatch.setattr(pet_platform, "autostart_enabled", lambda: True)
    assert "开机自启: 已打开" in app.describe(home, config_from_dict({}, env={}))
    monkeypatch.setattr(pet_platform, "autostart_supported", lambda: False)
    assert "开机自启: 这种运行方式下设置不了" in app.describe(home, config_from_dict({}, env={}))


def test_hiding_the_pet_and_closing_settings_does_not_quit_the_app(silent_app, qapp):
    """托盘类应用的标准行为：退出只走菜单，不靠「最后一个窗口关闭」。"""
    from PySide6.QtWidgets import QApplication

    pet = silent_app()
    pet.window.stop()
    assert QApplication.instance().quitOnLastWindowClosed() is False
    pet.window.start()
    pet.window.set_hidden(True)  # 先藏一会儿
    pet.open_settings()
    pet.settings.reject()  # 这时设置窗口是唯一可见的窗口，关掉它
    QApplication.instance().processEvents()
    assert not pet.window.isVisible()  # 应用没有退出，桌宠只是藏着
    pet.window.set_hidden(False)
    pet.window.stop()
    pet.window.close()


def test_nested_event_loops_keep_working_after_windows_close(silent_app, qapp, qtbot):
    from PySide6.QtWidgets import QApplication

    """回归测试。开着「最后一个窗口关闭就退出」时，窗口关掉后 Qt 会补一个退出，
    它会让之后所有嵌套的事件循环立刻返回、不再派发事件（pytest-qt 的 waitUntil 就靠嵌套循环）。"""
    from PySide6.QtCore import QThread, Signal

    class Worker(QThread):
        done = Signal(str)

        def run(self):
            self.done.emit("ok")

    pet = silent_app()
    pet.window.start()
    pet.window.stop()
    pet.window.close()
    QApplication.instance().processEvents()

    got = []
    worker = Worker()
    worker.done.connect(got.append)
    worker.start()
    qtbot.wait(300)
    worker.wait()
    assert got == ["ok"]

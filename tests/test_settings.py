"""设置窗口：没有保存按钮，改了什么就立刻落盘并生效，而且绝不碰系统里真的开机自启。"""

import json
import sys
import time
from pathlib import Path

import pytest
from conftest import FakeWinreg

from deskling import platform
from deskling.ai import client as ai_client
from deskling.core import paths
from deskling.core.config import config_from_dict, read_config_file
from deskling.ui.settings import SettingsDialog, _Switch

KEY = "sk-original-1234567890"


@pytest.fixture
def make(tmp_path, qtbot, autostart, monkeypatch):
    """建一个设置窗口。返回 (窗口, 主目录, 保存回调收到的内容)。"""
    built = []

    def _make(config=None, muted=False, diagnose=None):
        home = tmp_path / "home"
        home.mkdir(exist_ok=True)
        saved = []
        config = config or config_from_dict({"ai": {"api_key": KEY, "model": "m0"}}, env={})
        monkeypatch.setattr(platform, "open_file", lambda path: True)
        dialog = SettingsDialog(
            config,
            home=home,
            muted=muted,
            on_save=lambda cfg, is_muted: saved.append((cfg, is_muted)),
            diagnose=diagnose,
        )
        qtbot.addWidget(dialog)
        built.append((dialog, home, saved))
        return built[-1]

    return _make


def read(home):
    return json.loads((home / paths.CONFIG_FILE).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 打开时显示的是现在的值
def test_dialog_shows_current_values(make):
    dialog, _home, _saved = make(
        config_from_dict(
            {
                "sleep": {"auto_min": 7, "auto_max": 30, "idle_sleep_sec": 42},
                "behavior": {"nap_chance": 0.35, "random_call_interval": 99},
                "ai": {"api_key": KEY, "model": "m0", "api_base": "https://x/v1"},
            },
            env={},
        ),
        muted=True,
    )
    assert (dialog.nap_min.value(), dialog.nap_max.value(), dialog.idle_sleep.value()) == (
        7,
        30,
        42,
    )
    assert dialog.nap_chance.value() == 35 and dialog.call_interval.value() == 99
    assert dialog.api_key.text() == KEY
    assert dialog.model.text() == "m0"  # 地址/模型摆出存好的值，看得见才敢确认它存了
    assert dialog.api_base.text() == "https://x/v1"
    assert dialog.sound.isChecked() is False  # muted=True 进来，叫声是关的
    assert dialog.is_muted() is True


def test_key_is_masked_until_shown(make, qtbot):
    from PySide6.QtWidgets import QLineEdit

    dialog, _home, _saved = make()
    assert dialog.api_key.echoMode() == QLineEdit.EchoMode.Password
    dialog._show_key_action.setChecked(True)  # 框内的眼睛：显示明文
    assert dialog.api_key.echoMode() == QLineEdit.EchoMode.Normal


# ---------------------------------------------------------------- 改动即时落盘
def _settled(dialog, timeout=2.0):
    """等数字框的防抖过去，落盘并应用完成（要跑事件循环，QTimer 才会触发）。"""
    from PySide6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if not dialog._save_timer.isActive():
            return True
        time.sleep(0.01)
    return False


def test_editing_a_value_writes_and_applies_at_once(make, clean_env):
    dialog, home, saved = make(muted=False)
    dialog.idle_sleep.setValue(0)
    dialog.call_interval.setValue(600)
    dialog.sound.setChecked(False)
    dialog.model.setText("new-model")
    dialog.model.editingFinished.emit()  # 文本框在失焦/回车时才算数
    (home / paths.CONFIG_FILE).write_text('{"_说明": "留着我"}', encoding="utf-8")

    assert _settled(dialog) and len(saved) == 1
    new_config, muted = saved[0]
    assert muted is True
    assert new_config.sleep.idle_sleep_sec == 0
    assert new_config.behavior.random_call_interval == 600
    assert new_config.ai.model == "new-model"
    data = read(home)
    assert data["_说明"] == "留着我"  # 原有的内容还在
    assert data["sleep"] == {"auto_min": 12, "auto_max": 20, "idle_sleep_sec": 0}
    assert "api_key" not in data["ai"]  # 没动过的 Key 不被写进文件


def test_nothing_is_written_until_something_changes(make, clean_env):
    dialog, home, saved = make()
    time.sleep(0.6)  # 比防抖久一点：没改动就不该有动静
    assert saved == []
    assert not (home / paths.CONFIG_FILE).exists()


def test_api_key_is_written_only_after_it_is_edited(make, clean_env):
    dialog, home, _saved = make(muted=False)
    dialog.api_key.setText(
        "sk-abcdef-typed-not-counted"
    )  # 程序改的不算用户改的；值长得假，敏感信息扫描能认出
    dialog.idle_sleep.setValue(0)
    assert _settled(dialog)
    assert "api_key" not in read(home)["ai"]


def test_an_edited_key_is_saved(make, clean_env, qtbot):
    dialog, home, _saved = make(muted=False)
    dialog.api_key.clear()
    qtbot.keyClicks(dialog.api_key, "sk-typed-by-user-1234567890")
    qtbot.keyPress(dialog.api_key, __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Key.Key_Return)
    assert _settled(dialog)
    assert read(home)["ai"]["api_key"] == "sk-typed-by-user-1234567890"


def test_backwards_nap_range_is_straightened(make, clean_env):
    dialog, home, _saved = make(muted=False)
    dialog.nap_min.setValue(40)
    dialog.nap_max.setValue(10)
    assert _settled(dialog)
    assert read(home)["sleep"] == {"auto_min": 10, "auto_max": 40, "idle_sleep_sec": 300}


def test_what_was_saved_can_be_read_back(make, clean_env):
    dialog, home, saved = make(muted=False)
    dialog.nap_chance.setValue(80)
    dialog.daily_lines.setChecked(False)
    assert _settled(dialog)
    ((new_config, _muted),) = saved
    assert new_config == read_config_file(home / paths.CONFIG_FILE, env={})
    assert new_config.behavior.nap_chance == 0.8
    assert new_config.ai.daily_lines_enabled is False


# ---------------------------------------------------------------- 开机自启：只认系统
def test_autostart_is_toggled_through_the_system_not_the_config_file(make, autostart, clean_env):
    dialog, home, _saved = make(muted=False)
    assert dialog.autostart.isChecked() is False  # 系统里现在是关的
    dialog.autostart.setChecked(True)
    assert autostart["calls"] == [True] and autostart["enabled"] is True
    # 配置文件里不存这个状态（即时模式下压根没动过配置文件）
    data = read(home) if (home / paths.CONFIG_FILE).exists() else {}
    assert "autostart" not in json.dumps(data)


def test_checkbox_reflects_the_system_even_if_it_was_changed_elsewhere(make, autostart):
    autostart["enabled"] = True
    dialog, _home, _saved = make(muted=False)
    assert dialog.autostart.isChecked() is True


def test_turning_autostart_off_removes_it(make, autostart, clean_env):
    autostart["enabled"] = True
    dialog, _home, _saved = make(muted=False)
    dialog.autostart.setChecked(False)
    assert autostart["calls"] == [False] and autostart["enabled"] is False


def test_a_failed_autostart_change_rolls_the_switch_back(make, autostart, clean_env):
    autostart["error"] = "没能打开开机自启：拒绝访问"
    dialog, home, saved = make(muted=False)
    dialog.autostart.setChecked(True)
    assert dialog.autostart.isChecked() is False  # 开关回滚到系统里的事实
    assert "拒绝访问" in dialog._status.text()
    assert saved == [] and not (home / paths.CONFIG_FILE).exists()


def test_unchanged_autostart_is_left_alone(make, autostart, clean_env):
    dialog, _home, _saved = make(muted=False)
    dialog.idle_sleep.setValue(0)
    assert _settled(dialog)
    assert autostart["calls"] == []


def test_autostart_is_disabled_when_the_system_cannot_do_it(make, autostart, clean_env):
    autostart["supported"] = False
    dialog, _home, _saved = make(muted=False)
    assert dialog.autostart.isEnabled() is False and dialog.autostart.isChecked() is False
    assert autostart["calls"] == []


# ---------------------------------------------------------------- 测试连接
def test_connection_test_reports_success(make, qtbot, monkeypatch):
    monkeypatch.setattr(
        "deskling.ui.settings.chat_completion",
        lambda ai, messages, **kw: json.dumps({"say": "喵"}, ensure_ascii=False),
    )
    dialog, _home, _saved = make(muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert dialog.ping_status.styleSheet() == ""  # 成功不标红
    assert "喵" not in dialog.ping_status.text()  # 只报通不通，不展示回复内容


def test_connection_test_counts_an_unreadable_reply_as_reachable(make, qtbot, monkeypatch):
    """服务器应答了、只是内容读不出来：链路是通的，也算成功。"""

    def unreadable(ai, messages, **kw):
        raise ai_client.AIError("回复是空的", kind="empty")

    monkeypatch.setattr("deskling.ui.settings.chat_completion", unreadable)
    dialog, _home, _saved = make(muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert dialog.ping_status.styleSheet() == ""


def test_line_length_cap_is_saved(make, qtbot):
    dialog, home, _saved = make(muted=False)
    dialog.reply_max_chars.setValue(150)
    assert _settled(dialog)
    assert read(home)["ai"]["reply_max_chars"] == 150


def test_connection_test_reports_failure(make, qtbot, monkeypatch):
    def fail(ai, messages, **kw):
        raise ai_client.AIError("API Key 不对，去配置里看看（HTTP 401）", kind="http", status=401)

    monkeypatch.setattr("deskling.ui.settings.chat_completion", fail)
    dialog, _home, _saved = make(muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "API Key" in dialog.ping_status.text(), timeout=5000)
    assert "#b4433a" in dialog.ping_status.styleSheet()


def test_connection_test_needs_a_key(make, monkeypatch):
    monkeypatch.setattr(
        "deskling.ui.settings.chat_completion",
        lambda *a, **k: pytest.fail("没有 Key 不应该发请求"),
    )
    dialog, _home, _saved = make(config=config_from_dict({}, env={}), muted=False)
    dialog._test_connection()
    assert "API Key" in dialog.ping_status.text()


def test_connection_test_uses_what_is_typed_not_what_is_saved(make, qtbot, monkeypatch):
    seen = []
    monkeypatch.setattr(
        "deskling.ui.settings.chat_completion",
        lambda ai, messages, **kw: seen.append(ai.model) or "ok",
    )
    dialog, _home, _saved = make(muted=False)
    dialog.model.setText("brand-new-model")
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert seen == ["brand-new-model"]


# ---------------------------------------------------------------- 诊断
def test_diagnose_button_writes_a_report_and_opens_it(make, monkeypatch, tmp_path):
    opened = []
    dialog, home, _saved = make(muted=False, diagnose=lambda: "诊断内容")
    monkeypatch.setattr(platform, "open_file", lambda path: opened.append(path) or True)
    dialog._run_diagnose()
    assert (home / "check-report.txt").read_text(encoding="utf-8") == "诊断内容\n"
    assert opened == [home / "check-report.txt"]


# ---------------------------------------------------------------- 开机自启的三个平台实现
def test_macos_autostart_writes_a_launch_agent(tmp_path):
    import plistlib

    from deskling.core import paths
    from deskling.platform import macos

    home = tmp_path / "home"
    assert macos.set_autostart(True, home=home) is None
    agent = plistlib.loads(macos.autostart_path(home).read_bytes())
    assert agent["Label"].endswith(".autostart") and agent["RunAtLoad"] is True
    if paths.is_frozen():
        assert agent["ProgramArguments"] == [sys.executable]
    else:
        assert agent["ProgramArguments"][1:] == ["-m", "deskling"]
        src = Path(agent["EnvironmentVariables"]["PYTHONPATH"])
        assert (src / "deskling" / "__init__.py").is_file()  # PYTHONPATH 真的指得到包
    assert macos.set_autostart(False, home=home) is None
    assert not macos.autostart_path(home).exists()
    assert macos.set_autostart(False, home=home) is None  # 本来就没开，再关一次也不报错


def test_windows_autostart_writes_a_run_entry(fake_winreg):
    from deskling.platform import windows

    reg = fake_winreg
    assert windows.autostart_enabled(reg=reg) is False
    assert windows.set_autostart(True, reg=reg) is None
    assert windows.autostart_enabled(reg=reg) is True
    command = reg.values()[windows.VALUE_NAME]
    assert "deskling" in command
    assert windows.set_autostart(False, reg=reg) is None
    assert windows.autostart_enabled(reg=reg) is False
    assert windows.set_autostart(False, reg=reg) is None


def test_windows_autostart_reports_errors(fake_winreg):
    from deskling.platform import windows

    class Locked(FakeWinreg):
        def OpenKey(self, root, path, reserved=0, access=0):
            raise OSError("拒绝访问")

    assert "拒绝访问" in windows.set_autostart(True, reg=Locked())
    assert "拒绝访问" in windows.set_autostart(False, reg=Locked())


def test_linux_autostart_writes_a_desktop_entry(tmp_path):
    from deskling.platform import linux

    home = tmp_path / "home"
    assert linux.set_autostart(True, home=home) is None
    entry = linux.autostart_path(home).read_text(encoding="utf-8")
    assert entry.startswith("[Desktop Entry]") and "Exec=" in entry and "deskling" in entry
    assert linux.set_autostart(False, home=home) is None
    assert not linux.autostart_path(home).exists()


def test_facade_functions_never_raise(monkeypatch):
    class Broken:
        autostart_supported = autostart_enabled = staticmethod(lambda: 1 / 0)

        @staticmethod
        def set_autostart(enabled):
            raise RuntimeError("炸了")

    monkeypatch.setattr(platform, "current", lambda: Broken())
    assert platform.autostart_supported() is False
    assert platform.autostart_enabled() is False
    assert "炸了" in platform.set_autostart(True)


# ---------------------------------------------------------------- 界面语言
def test_language_choice_is_saved_and_applies_at_once(make, clean_env):
    dialog, home, saved = make(muted=False)
    dialog.language.setCurrentIndex(dialog.language.findData("en"))
    assert len(saved) == 1  # 语言不进防抖，立刻落盘
    assert read(home)["ui"] == {"language": "en"}
    ((new_config, _muted),) = saved
    assert new_config.ui.language == "en"


def test_language_defaults_to_the_configured_value(make):
    dialog, _home, _saved = make(
        config=config_from_dict({"ui": {"language": "en"}}, env={}), muted=False
    )
    assert dialog.current_language() == "en"


def test_dialog_speaks_the_current_ui_language(make):
    from deskling.core import i18n

    i18n.set_language("en")
    try:
        dialog, _home, _saved = make(muted=False)
        from PySide6.QtWidgets import QToolButton

        assert dialog.windowTitle() == "Settings · Deskling"
        navs = [b.text() for b in dialog.findChildren(QToolButton) if b.objectName() == "nav"]
        assert navs[0] == "General"
        assert dialog._status.text() == "Changes apply instantly"
    finally:
        i18n.set_language("zh")


def test_switching_language_refreshes_everything(make):
    """开着窗口换语言：窗口标题、数字框单位、语言下拉都要跟着换，不能留夹生文案。"""
    from deskling.core import i18n

    dialog, _home, _saved = make(muted=False)
    assert dialog.windowTitle() == "设置 · Deskling"  # 建窗口时是中文
    assert dialog.nap_min.suffix() == " 秒"
    assert dialog.daily_count.suffix() == " 句"
    assert dialog.language.itemText(0) == "自动（跟随系统）"

    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert dialog.windowTitle() == "Settings · Deskling"
        assert dialog.nap_min.suffix() == " s"
        assert dialog.call_interval.suffix() == " s"
        assert dialog.daily_count.suffix() == " lines"
        assert dialog.language.itemText(0) == "Automatic (follow system)"
    finally:
        i18n.set_language("zh")
    dialog._retranslate()
    assert dialog.windowTitle() == "设置 · Deskling"
    assert dialog.daily_count.suffix() == " 句"


# ---------------------------------------------------------------- 动效与减弱动态
def _drive(dialog, ms=400):
    """跑一会儿事件循环，让动画播完。"""
    from PySide6.QtCore import QElapsedTimer

    timer = QElapsedTimer()
    timer.start()
    while not timer.hasExpired(ms):
        qapp_process_events()


def qapp_process_events():
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()


def test_reduced_motion_removes_displacement(make, monkeypatch):
    """系统开「减弱动态效果」：换页只剩淡入，页面不位移，胶囊直接落位。"""
    import pytest

    pytest.importorskip("PySide6")
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    dialog, _home, _saved = make(muted=False)
    dialog.show()
    qapp_process_events()
    page_before = dialog._content.currentWidget().pos()

    dialog._nav_buttons[1].setChecked(True)
    dialog._slide_pill(animate=True)  # 内部应因减弱动态直接落位，不播动画
    dialog._content.setCurrentIndex(1)
    for _ in range(5):
        qapp_process_events()
    assert dialog._content.currentWidget().pos() == page_before  # 页面没有位移
    g = dialog._nav_buttons[1].geometry()
    target = __import__("PySide6.QtCore", fromlist=["QRect"]).QRect(
        g.x() - 4, g.y() - 2, g.width() + 8, g.height() + 4
    )
    assert dialog._pill.geometry() == target  # 胶囊立刻落到新位置（没有中间帧）


def test_page_switch_slides_in_and_settles(make, monkeypatch):
    """正常动效：新页从侧栏同侧（左侧）进入，动画结束钉回真实位置。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: False)
    dialog, _home, _saved = make(muted=False)
    dialog.show()
    for _ in range(5):
        qapp_process_events()
    final = dialog._content.widget(1).pos()

    dialog._nav_buttons[1].setChecked(True)
    dialog._content.setCurrentIndex(1)
    qapp_process_events()
    assert dialog._content.widget(1).x() <= final.x()  # 动画中在落位左侧（从左进入）
    _drive(dialog, 400)
    assert dialog._content.widget(1).pos() == final  # 末帧钉回真实位置


def test_rapid_page_switching_never_sticks(make, monkeypatch):
    """快速连点：中途换目标也从当前帧接管，最后一页落位正确、不锁死。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: False)
    dialog, _home, _saved = make(muted=False)
    dialog.show()
    for _ in range(5):
        qapp_process_events()

    for i in (1, 2, 0):  # 连着点三个分类
        dialog._nav_buttons[i].setChecked(True)
        dialog._content.setCurrentIndex(i)
        for _ in range(3):
            qapp_process_events()
    _drive(dialog, 500)
    current = dialog._content.widget(0)
    expected = current.pos()
    _drive(dialog, 300)
    assert dialog._content.currentWidget() is current
    assert current.pos() == expected  # 停在真实落位，不漂移


# ---------------------------------------------------------------- 资源包
def test_pack_switches_list_packs_and_values_follow_them(make, tmp_path):
    """主目录 packs/ 里有的包出现在设置里；开关状态进 values。"""
    home = tmp_path / "home"
    pack_root = home / "packs" / "cat_fashion"
    pack_root.mkdir(parents=True)
    (pack_root / "pack.json").write_text(
        json.dumps(
            {"id": "cat_fashion", "name": "猫猫换装", "description": "给猫猫加一套夜行配色"}
        ),
        encoding="utf-8",
    )
    dialog, _home, _saved = make()
    assert dialog.packs_enabled() == ()  # 默认不启用（显式白名单）
    dialog._pack_switches["cat_fashion"].setChecked(True)
    assert dialog.values().packs.enabled == ("cat_fashion",)
    dialog._pack_switches["cat_fashion"].setChecked(False)
    assert dialog.values().packs.enabled == ()


def test_packs_get_their_own_tab(make, tmp_path):
    """资源包独立一页：侧栏四个分类，最后一页是包列表（不在常规页里）。"""
    home = tmp_path / "home"
    pack_root = home / "packs" / "cat_fashion"
    pack_root.mkdir(parents=True)
    (pack_root / "pack.json").write_text(
        json.dumps({"id": "cat_fashion", "name": "猫猫换装"}), encoding="utf-8"
    )
    dialog, _home, _saved = make()
    assert len(dialog._nav_buttons) == 4
    dialog._nav_buttons[3].setChecked(True)
    dialog._content.setCurrentIndex(3)
    page = dialog._content.widget(3)
    assert dialog._pack_switches["cat_fashion"] in page.findChildren(_Switch)


def test_open_packs_dir_creates_the_folder_first(make, tmp_path, monkeypatch):
    """「打开包目录」先把还不存在的 packs/ 建出来再打开——对着不存在的
    路径 open，macOS 上只会静默失败，按钮看起来就是「没反应」。"""
    dialog, home, _saved = make()
    # make 内部也 patch 了 open_file，这里要放在它之后才盖得住
    opened = []
    monkeypatch.setattr(platform, "open_file", lambda path: opened.append(Path(path)) or True)
    assert not (home / "packs").exists()
    dialog._open_packs_dir()
    assert (home / "packs").is_dir()
    assert opened == [home / "packs"]

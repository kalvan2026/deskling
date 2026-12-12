"""设置窗口：没有保存按钮，改了什么就立刻落盘并生效，而且绝不碰系统里真的开机自启。"""

import dataclasses
import io
import json
import sys
import threading
import time
import typing
import urllib.error
from pathlib import Path

import pytest
from conftest import FakeWinreg
from PySide6.QtCore import QPoint, Qt, QTime
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QLabel,
    QMessageBox,
    QPushButton,
    QToolButton,
)

from deskling import platform
from deskling.ai import client as ai_client
from deskling.ai import providers
from deskling.core import i18n, paths
from deskling.core.config import (
    IMPORT_MAX_BYTES,
    AppConfig,
    config_from_dict,
    persisted_keys,
    read_config_file,
)
from deskling.plugins.base import (
    ACTIVE,
    CHOICE,
    FAILED,
    LINES,
    OFF,
    PATH,
    PERM_FILES,
    PERM_LOCATION,
    PICK_FOLDER,
    SETUP,
    STARTING,
    Integration,
    Setting,
    Status,
)
from deskling.plugins.host import PluginHost
from deskling.ui import fonts
from deskling.ui.integrations import BUTTON_WIDTH, FIELD_WIDTH
from deskling.ui.settings import BAR_DOT, NOTE_ERROR_CSS, SettingsDialog, _Switch

KEY = "sk-original-1234567890"

# 设置窗口的十个分类：内容区和侧栏用同一个下标，从上到下就是这个顺序
GENERAL, RHYTHM, FOCUS, COMPANY, MEMORY, AI, PACKS, PLUGINS, HOTKEYS, ADVANCED = range(10)


class Sample(Integration):
    """样例集成：问两样——一行字、几个里挑一个。"""

    id = "sample"
    permissions = (PERM_FILES,)
    settings = (Setting("city"), Setting("unit", CHOICE, default="c", choices=("c", "f")))


class Demo(Integration):
    """另一样例：问一个文件和好几行。"""

    id = "demo"
    permissions = (PERM_FILES, PERM_LOCATION)
    settings = (Setting("todo", PATH), Setting("repos", LINES))


# 样例集成那几句话（中, 英）。内置集成的话在词条表里；测试里的这两条现写，
# 不然窗口上那一块是一串键名
SAMPLE_WORDS = {
    "plug_name_sample": ("样例", "Sample"),
    "plug_what_sample": ("拿一座城市做例子。", "Takes a city as an example."),
    "plug_set_sample_city": ("城市", "City"),
    "plug_set_sample_city_why": ("它只拿这个做例子。", "It only uses this as an example."),
    "plug_set_sample_unit": ("怎么写温度", "Unit"),
    "plug_set_sample_unit_why": ("摄氏还是华氏。", "Celsius or Fahrenheit."),
    "plug_opt_sample_unit_c": ("摄氏", "Celsius"),
    "plug_opt_sample_unit_f": ("华氏", "Fahrenheit"),
    "plug_name_demo": ("演示", "Demo"),
    "plug_what_demo": ("问一个文件和好几行。", "Asks for a file and several lines."),
    "plug_set_demo_todo": ("待办", "To-do"),
    "plug_set_demo_todo_why": ("一个文件。", "One file."),
    "plug_set_demo_repos": ("仓库", "Repos"),
    "plug_set_demo_repos_why": ("一行一个。", "One per line."),
}


@pytest.fixture(autouse=True)
def sample_words(monkeypatch):
    """样例集成那几句话，两种语言都给上。"""
    i18n._ensure_loaded()
    for key, (zh, en) in SAMPLE_WORDS.items():
        monkeypatch.setitem(i18n._catalogs["zh"], key, zh)
        monkeypatch.setitem(i18n._catalogs["en"], key, en)


class _Host:
    """集成宿主的替身：名单和每条此刻的状态都是给定的。"""

    def __init__(self, *classes, **statuses):
        self._classes = classes
        self.statuses = statuses

    @property
    def known(self):
        return self._classes

    def status(self, plugin_id):
        return self.statuses.get(plugin_id, Status(OFF))


@pytest.fixture(autouse=True)
def default_text_size():
    """下面的测试会换界面字号。换完回到默认档，不带到别的测试里去。"""
    yield
    fonts.set_text_size(fonts.DEFAULT_TEXT_SIZE)


@pytest.fixture
def make(tmp_path, qtbot, autostart, monkeypatch):
    """建一个设置窗口。返回 (窗口, 主目录, 保存回调收到的内容)。"""
    built = []

    def _make(config=None, muted=False, diagnose=None, on_save=None, **extra):
        """``extra`` 原样交给 SettingsDialog（记忆页的三个回调这些）。
        ``on_save`` 不给就是只记账的那一个。"""
        home = tmp_path / "home"
        home.mkdir(exist_ok=True)
        saved = []
        config = config or config_from_dict({"ai": {"api_key": KEY, "model": "m0"}}, env={})
        monkeypatch.setattr(platform, "open_file", lambda path: True)
        # 默认带着样例集成：集成页才有东西可看。测试要别的名单、或者不要宿主，自己传
        extra.setdefault("integrations", PluginHost([Sample]))
        dialog = SettingsDialog(
            config,
            home=home,
            muted=muted,
            on_save=on_save or (lambda cfg, is_muted: saved.append((cfg, is_muted))),
            diagnose=diagnose,
            **extra,
        )
        qtbot.addWidget(dialog)
        built.append((dialog, home, saved))
        return built[-1]

    return _make


def read(home):
    return json.loads((home / paths.CONFIG_FILE).read_text(encoding="utf-8"))


def _written_config(home, data):
    """主目录里现成的一份 config.json（``make`` 只拿配置建窗口，不往磁盘写）。"""
    text = json.dumps(data, ensure_ascii=False)
    (home / paths.CONFIG_FILE).write_text(text, encoding="utf-8")
    return text


def _incoming(tmp_path, data):
    """一份拿来导入的文件：给的是文字就照写，给的是字典就写成 JSON。"""
    path = tmp_path / "incoming.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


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


def test_nothing_is_written_until_something_changes(make, clean_env, qapp):
    dialog, home, saved = make()
    # 跑着事件循环等：防抖定时器真有机会触发（谁来一下，这里就会露馅）
    end = time.monotonic() + 0.8
    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)
    assert saved == []
    assert not (home / paths.CONFIG_FILE).exists()
    assert dialog._status.text() == "改动即时生效"  # 没改过，就别闪「已保存」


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
class _Response:
    """「测试连接」的假应答：读出来就是一段 JSON，用完就关。"""

    def __init__(self, body):
        self._body = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _says(text):
    return _Response({"choices": [{"message": {"content": text}}]})


def _offline(handler):
    """「测试连接」用的网络替身：请求交给 ``handler``，一个字节都不出这台机器。
    返回 (替身, 它收到的请求)。"""
    requests = []

    def opener(request, timeout=None):
        requests.append(request)
        return handler(request)

    return opener, requests


def _test_with(monkeypatch, opener):
    """让窗口里的「测试连接」走真的 test_connection，只把网络换成 ``opener``。"""
    monkeypatch.setattr(
        "deskling.ui.settings.test_connection",
        lambda ai: ai_client.test_connection(ai, opener=opener),
    )


def test_connection_test_reports_success(make, qtbot, monkeypatch):
    opener, requests = _offline(lambda request: _says("喵"))
    _test_with(monkeypatch, opener)
    dialog, _home, _saved = make(muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert dialog.ping_status.styleSheet() == ""  # 成功不标红
    assert "喵" not in dialog.ping_status.text()  # 只报通不通，不展示回复内容
    assert dialog.test_btn.isEnabled()  # 回来之后按钮亮回来
    (request,) = requests
    sent = json.loads(request.data.decode("utf-8"))
    assert sent["model"] == "m0"  # 用的是界面上此刻的模型
    assert sent["max_tokens"] == ai_client.PING_MAX_TOKENS  # 只验证链路，回复的预算给到最小


def test_connection_test_counts_an_unreadable_reply_as_reachable(make, qtbot, monkeypatch):
    """服务器应答了、只是内容读不出来：链路是通的，也算成功。"""
    opener, _requests = _offline(lambda request: _Response({"choices": "看不懂"}))
    _test_with(monkeypatch, opener)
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
    def refuse(request):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))

    opener, _requests = _offline(refuse)
    _test_with(monkeypatch, opener)
    dialog, _home, _saved = make(muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "API Key" in dialog.ping_status.text(), timeout=5000)
    assert "#b4433a" in dialog.ping_status.styleSheet()
    assert dialog.test_btn.isEnabled()


def test_connection_test_needs_a_key(make, monkeypatch):
    opener, requests = _offline(lambda request: pytest.fail("没有 Key 不应该发请求"))
    _test_with(monkeypatch, opener)
    dialog, _home, _saved = make(config=config_from_dict({}, env={}), muted=False)
    dialog._test_connection()
    assert "API Key" in dialog.ping_status.text()
    assert requests == []


def test_connection_test_uses_what_is_typed_not_what_is_saved(make, qtbot, monkeypatch):
    seen = []

    def note(request):
        seen.append(json.loads(request.data.decode("utf-8"))["model"])
        return _says("好")

    opener, _requests = _offline(note)
    _test_with(monkeypatch, opener)
    dialog, _home, _saved = make(muted=False)
    dialog.model.setText("brand-new-model")
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert seen == ["brand-new-model"]


def test_local_models_are_tested_without_a_key(make, qtbot, monkeypatch):
    """地址指向本机（Ollama）：不填 Key 也让测，请求里也不带 Authorization。"""
    opener, requests = _offline(lambda request: _says("在"))
    _test_with(monkeypatch, opener)
    config = config_from_dict(
        {"ai": {"api_base": "http://127.0.0.1:11434/v1/chat/completions"}}, env={}
    )
    dialog, _home, _saved = make(config=config, muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    (request,) = requests
    assert not request.has_header("Authorization")


def _slow_server():
    """一个迟迟不回的服务器：等到有人放行才应答。返回 (放行的开关, 它收到请求的信号)。"""
    release, entered = threading.Event(), threading.Event()

    def handler(request):
        entered.set()
        release.wait(5)
        return _says("好")

    return release, entered, handler


def test_connection_button_greys_out_while_the_request_is_in_flight(make, qtbot, monkeypatch):
    """等着的时候按钮先灰掉，连点也起不了第二条线程；回来再亮。"""
    release, entered, handler = _slow_server()
    opener, requests = _offline(handler)
    _test_with(monkeypatch, opener)
    dialog, _home, _saved = make(muted=False)
    dialog.test_btn.click()
    assert dialog.test_btn.isEnabled() is False
    assert dialog.ping_status.text() == "正在连接…"
    qtbot.waitUntil(entered.is_set, timeout=2000)
    dialog._test_connection()  # 还在等：这一下不该再发请求
    assert len(requests) == 1
    release.set()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert dialog.test_btn.isEnabled()


def test_closing_the_window_while_testing_waits_for_the_request(make, qtbot, monkeypatch):
    """请求还没回来就关窗：等它收了尾再关，不留一条还在跑的线程。"""
    release, entered, handler = _slow_server()
    opener, _requests = _offline(handler)
    _test_with(monkeypatch, opener)
    dialog, _home, _saved = make(muted=False)
    dialog.show()
    dialog._test_connection()
    qtbot.waitUntil(entered.is_set, timeout=2000)
    threading.Timer(0.3, release.set).start()  # 关窗等着的时候服务器才回
    started = time.monotonic()
    dialog.close()
    assert not dialog.isVisible()
    assert time.monotonic() - started >= 0.2, "没等请求回来就关了"
    assert not dialog._ping.isRunning()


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
    assert read(home)["ui"] == {"language": "en", "text_size": "m", "high_contrast": False}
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
    dialog._content.setCurrentIndex(RHYTHM)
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
    dialog._content.setCurrentIndex(RHYTHM)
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
    """资源包独立一页：包列表自己一页，不挤在常规页里。"""
    home = tmp_path / "home"
    pack_root = home / "packs" / "cat_fashion"
    pack_root.mkdir(parents=True)
    (pack_root / "pack.json").write_text(
        json.dumps({"id": "cat_fashion", "name": "猫猫换装"}), encoding="utf-8"
    )
    dialog, _home, _saved = make()
    assert len(dialog._nav_buttons) == 10
    dialog._nav_buttons[PACKS].setChecked(True)
    dialog._content.setCurrentIndex(PACKS)
    page = dialog._content.widget(PACKS)
    assert dialog._pack_switches["cat_fashion"] in page.findChildren(_Switch)


def test_packs_page_says_what_is_wrong_with_a_pack(make, tmp_path):
    """包出了问题，在它那一行下面照实写。pack.json 坏了的不看开关（开了也没用）；
    装进去的时候出的问题开着才说，而且只说应用层刚装完递过来的。"""
    from deskling import packs

    home = tmp_path / "home"
    (home / "packs" / "broken").mkdir(parents=True)
    (home / "packs" / "broken" / "pack.json").write_text("{", encoding="utf-8")
    (home / "packs" / "fine").mkdir(parents=True)
    (home / "packs" / "fine" / "pack.json").write_text(
        json.dumps({"id": "fine", "name": "好好的"}), encoding="utf-8"
    )
    quirky = home / "packs" / "quirky"
    (quirky / "voices").mkdir(parents=True)
    (quirky / "pack.json").write_text(
        json.dumps({"id": "quirky", "name": "有点毛病"}), encoding="utf-8"
    )
    (quirky / "voices" / "cat.json").write_text(json.dumps({"keys": "nope"}), encoding="utf-8")
    try:
        packs.apply(home, ["quirky"])
        dialog, _home, _saved = make(config_from_dict({"packs": {"enabled": ["quirky"]}}, env={}))
        notes = dialog._pack_notes
        assert not notes["broken"].isHidden() and "pack.json" in notes["broken"].text()
        assert not notes["quirky"].isHidden() and "cat.json" in notes["quirky"].text()
        assert notes["fine"].isHidden()  # 没问题的包一个字都不多占
        assert not notes["quirky"].text().startswith("⚠ ⚠")  # 一条就是一行

        dialog._pack_switches["quirky"].setChecked(False)  # 不装了，那句话跟着收回去
        assert notes["quirky"].isHidden()
        dialog._pack_switches["quirky"].setChecked(True)
        assert not notes["quirky"].isHidden()  # 又开着了：上回装的时候是这样的
        packs.restore_all()  # 应用层重装了一遍（这回包修好了），递过来的是「没问题」
        dialog.show_pack_issues()
        assert notes["quirky"].isHidden()
        packs.apply(home, ["quirky"])
        dialog.show_pack_issues()
        assert not notes["quirky"].isHidden()
    finally:
        packs.restore_all()


def test_pack_note_keeps_to_three_lines_and_points_at_the_diagnostics(make):
    """一个包毛病再多，设置里也只写三条：再多的去「诊断信息」里看整份的。"""
    from deskling.core import i18n

    lines = [f"第 {n} 条" for n in range(1, 6)]
    assert SettingsDialog._pack_note_text(lines[:3]).splitlines() == [
        "⚠ 第 1 条",
        "⚠ 第 2 条",
        "⚠ 第 3 条",
    ]
    assert SettingsDialog._pack_note_text(lines).splitlines()[-1] == (
        "⚠ " + i18n.tr("packs_more_issues", n=2)
    )
    i18n.set_language("en")
    try:
        text = SettingsDialog._pack_note_text(["某一条"])
        assert text.splitlines() == [
            "This pack has problems (the details below are in Chinese for now):",
            "⚠ 某一条",  # 问题本身的话只有中文：英文界面先说明一句
        ]
    finally:
        i18n.set_language("zh")


def test_packs_page_names_enabled_packs_that_are_gone(make, tmp_path):
    """配置里开着、包目录里却没有的包（挪走了、改名了）说一声；存一次设置它们就从清单里掉出去。"""
    home = tmp_path / "home"
    (home / "packs" / "here").mkdir(parents=True)
    (home / "packs" / "here" / "pack.json").write_text(
        json.dumps({"id": "here", "name": "在的"}), encoding="utf-8"
    )
    dialog, _home, _saved = make(
        config_from_dict({"packs": {"enabled": ["here", "moved", "ghost"]}}, env={})
    )
    page = dialog._content.widget(PACKS)
    texts = [label.text() for label in page.findChildren(QLabel)]
    assert any(text.startswith("配置里开着这几个包") and "ghost, moved" in text for text in texts)
    assert dialog.values().packs.enabled == ("here",)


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


# ---------------------------------------------------------------- 十个分类
def test_sidebar_lists_the_categories_and_each_page_sits_in_its_slot(make):
    """侧栏从上到下十个分类；内容区按同一个下标取页，所以每页得在自己的位置上。"""

    dialog, _home, _saved = make(open_privacy=lambda: None)
    navs = [b.text() for b in dialog.findChildren(QToolButton) if b.objectName() == "nav"]
    assert navs == [
        "常规",
        "作息",
        "专注",
        "陪伴",
        "记忆",
        "AI 对话",
        "资源包",
        "集成",
        "快捷键",
        "高级",
    ]
    content = dialog._content
    assert content.count() == 10
    general, rhythm, focus, company, memory, ai, _packs, _plugins, hotkeys, advanced = (
        content.widget(i) for i in range(10)
    )
    # 控件都嵌在各自的行里，问「这一页是不是它的祖先」
    assert general.isAncestorOf(dialog.volume) and general.isAncestorOf(dialog.sound)
    assert general.isAncestorOf(dialog.update_btn) and general.isAncestorOf(dialog.privacy_btn)
    assert rhythm.isAncestorOf(dialog.nap_min) and rhythm.isAncestorOf(dialog.bedtime_weekday)
    assert focus.isAncestorOf(dialog.quiet) and focus.isAncestorOf(dialog.focus_mode)
    assert focus.isAncestorOf(dialog.pomodoro_work) and focus.isAncestorOf(dialog.pomodoro_break)
    assert company.isAncestorOf(dialog.hourly_budget) and company.isAncestorOf(dialog.festivals)
    assert memory.isAncestorOf(dialog.memory)
    assert ai.isAncestorOf(dialog.api_key) and ai.isAncestorOf(dialog.ai_enabled)
    assert hotkeys.isAncestorOf(dialog.hotkeys_on)
    assert advanced.isAncestorOf(dialog.timeout) and advanced.isAncestorOf(dialog.export_btn)
    assert advanced.isAncestorOf(dialog.extra_body)
    assert dialog._memory_page_index == MEMORY
    assert [btn.text() for btn in dialog._nav_buttons] == navs


# ---------------------------------------------------------------- 常规页：音量
def test_volume_slider_shows_the_saved_volume(make):
    from PySide6.QtWidgets import QSlider

    dialog, _home, _saved = make(
        config=config_from_dict({"sound": {"volume": 0.37}}, env={}), muted=False
    )
    assert dialog.findChild(QSlider) is dialog.volume
    assert (dialog.volume.minimum(), dialog.volume.maximum(), dialog.volume.value()) == (0, 100, 37)
    assert dialog.volume_label.text() == "37 %"
    assert dialog.values().sound.volume == 0.37


def test_volume_slider_saves_the_volume(make, clean_env):
    dialog, home, saved = make(muted=False)
    dialog.volume.setValue(64)
    assert dialog.volume_label.text() == "64 %"  # 旁边的百分数立刻跟着动
    assert _settled(dialog) and len(saved) == 1
    assert read(home)["sound"] == {"volume": 0.64, "voice": False}
    (new_config, _muted) = saved[0]
    assert new_config.sound.volume == 0.64
    dialog.volume.setValue(0)
    assert _settled(dialog)
    assert read(home)["sound"] == {"volume": 0.0, "voice": False}  # 拉到头是 0，不是「没存」


def test_volume_slider_paints_its_own_track():
    """滑块的轨道是用主题配色画的，不能交回给系统。

    macOS 深色外观下系统的轨道是半透明的浅色，落在这块白底上就看不见了，
    只剩一枚悬空的圆把手。测试环境（fusion）里复现不出来，所以在这里守着这几条样式。
    """
    from deskling.ui import settings as settings_module

    style = settings_module.STYLE
    for selector in (
        "QSlider::groove:horizontal",
        "QSlider::sub-page:horizontal",
        "QSlider::handle:horizontal",
    ):
        assert selector in style, selector
    groove = style.split("QSlider::groove:horizontal", 1)[1].split("}", 1)[0]
    assert f"background: {settings_module.SWITCH_OFF}" in groove  # 没走到的那一截
    filled = style.split("QSlider::sub-page:horizontal", 1)[1].split("}", 1)[0]
    assert f"background: {settings_module.ACCENT}" in filled  # 走过的那一截，和开关一个颜色


# ---------------------------------------------------------------- 作息页：深夜作息
def test_bedtime_switch_greys_out_the_two_times_and_is_saved(make, clean_env):
    dialog, home, _saved = make()
    assert dialog.bedtime.isChecked()
    assert (dialog.bedtime_weekday.hhmm(), dialog.bedtime_weekend.hhmm()) == ("23:30", "00:30")
    assert all(row.isEnabled() for row in dialog._bedtime_rows)

    dialog.bedtime.setChecked(False)
    assert not any(row.isEnabled() for row in dialog._bedtime_rows)  # 两行连标签一起淡下去
    assert dialog.bedtime_weekday.isEnabled() is False
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert data["bedtime_enabled"] is False
    # 关掉只是不生效，时间留着：再打开还是自己定的那两个点
    assert (data["bedtime_weekday"], data["bedtime_weekend"]) == ("23:30", "00:30")

    dialog.bedtime.setChecked(True)
    assert all(row.isEnabled() for row in dialog._bedtime_rows)


def test_saved_bedtimes_are_shown_even_when_written_loosely(make, clean_env):
    """存成 "9:05" 也能读出来摆进框里；写坏了的那个回到默认值。"""
    from PySide6.QtCore import QTime

    config = config_from_dict(
        {"behavior": {"bedtime_weekday": "9:05", "bedtime_weekend": "写坏了"}}, env={}
    )
    assert config.behavior.bedtime_weekday == "09:05"  # config_from_dict 已经规整过了
    dialog, home, _saved = make(config=config)
    assert (dialog.bedtime_weekday.hhmm(), dialog.bedtime_weekend.hhmm()) == ("09:05", "00:30")
    dialog.bedtime_weekend.setTime(QTime(1, 15))
    assert _settled(dialog)
    assert read(home)["behavior"]["bedtime_weekend"] == "01:15"


def test_time_steps_in_quarter_hours_and_wraps_around_midnight(make):
    from PySide6.QtCore import QTime
    from PySide6.QtWidgets import QTimeEdit

    dialog, _home, _saved = make()
    edit = dialog.bedtime_weekday
    assert edit.displayFormat() == "HH:mm"  # 24 小时制
    edit.setTime(QTime(23, 50))
    edit.setCurrentSection(QTimeEdit.Section.MinuteSection)
    edit.stepBy(1)  # 向上一档：越过午夜回到 0 点
    assert edit.hhmm() == "00:00"
    edit.stepBy(-1)  # 向下一档：23:45
    assert edit.hhmm() == "23:45"
    edit.stepBy(-1)
    assert edit.hhmm() == "23:30"
    edit.stepBy(-2)  # 一次跨两档
    assert edit.hhmm() == "23:00"


# ---------------------------------------------------------------- 陪伴页
def test_company_page_saves_how_much_it_talks(make, clean_env):
    dialog, home, _saved = make()
    assert dialog.hourly_budget.value() == 2 and dialog.line_dedup.isChecked()
    assert (dialog.hourly_budget.minimum(), dialog.hourly_budget.maximum()) == (0, 20)
    dialog.hourly_budget.setValue(0)  # 0 = 不限
    dialog.line_dedup.setChecked(False)
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert data["hourly_line_budget"] == 0
    assert data["line_dedup_enabled"] is False


def test_quiet_hours_switch_off_saves_empty_strings(make, clean_env):
    """免打扰的开关关着，配置里两个时间就是空串（空串才表示「没开」）。"""
    config = config_from_dict(
        {"behavior": {"quiet_hours_start": "22:00", "quiet_hours_end": "08:00"}}, env={}
    )
    dialog, home, _saved = make(config=config)
    assert dialog.quiet.isChecked()
    assert (dialog.quiet_start.hhmm(), dialog.quiet_end.hhmm()) == ("22:00", "08:00")
    assert all(row.isEnabled() for row in dialog._quiet_rows)

    dialog.quiet.setChecked(False)
    assert not any(row.isEnabled() for row in dialog._quiet_rows)  # 两行置灰
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert (data["quiet_hours_start"], data["quiet_hours_end"]) == ("", "")


def test_turning_quiet_hours_on_saves_the_times(make, clean_env):
    from PySide6.QtCore import QTime

    dialog, home, _saved = make()  # 默认没开
    assert dialog.quiet.isChecked() is False
    assert not any(row.isEnabled() for row in dialog._quiet_rows)
    dialog.quiet.setChecked(True)
    assert all(row.isEnabled() for row in dialog._quiet_rows)
    # 刚打开、还没存过时间：框里摆的是建议值 22:00 ~ 08:00，可以跨过午夜
    assert (dialog.quiet_start.hhmm(), dialog.quiet_end.hhmm()) == ("22:00", "08:00")
    dialog.quiet_start.setTime(QTime(21, 30))
    dialog.quiet_end.setTime(QTime(7, 0))
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert (data["quiet_hours_start"], data["quiet_hours_end"]) == ("21:30", "07:00")


def test_focus_and_return_ritual_switches_are_saved(make, clean_env):
    dialog, home, _saved = make()
    assert dialog.focus_mode.isChecked() and dialog.return_ritual.isChecked()
    dialog.focus_mode.setChecked(False)
    dialog.return_ritual.setChecked(False)
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert data["focus_mode"] is False and data["return_ritual"] is False


def test_pomodoro_lengths_stay_in_range_and_are_saved(make, clean_env):
    config = config_from_dict({"pomodoro": {"work_min": 50, "break_min": 10}}, env={})
    dialog, home, _saved = make(config=config)
    assert (dialog.pomodoro_work.value(), dialog.pomodoro_break.value()) == (50, 10)
    assert (dialog.pomodoro_work.minimum(), dialog.pomodoro_work.maximum()) == (5, 120)
    assert (dialog.pomodoro_break.minimum(), dialog.pomodoro_break.maximum()) == (1, 60)
    dialog.pomodoro_work.setValue(999)  # 数字框自己会夹在范围里
    dialog.pomodoro_break.setValue(0)
    assert (dialog.pomodoro_work.value(), dialog.pomodoro_break.value()) == (120, 1)
    assert _settled(dialog)
    assert read(home)["pomodoro"] == {"work_min": 120, "break_min": 1}


# ---------------------------------------------------------------- 保存：以打开时的配置为底
def test_values_start_from_the_config_the_dialog_was_opened_with(make, monkeypatch):
    """界面上还没有的配置项，保存时要原样留着，不能被默认值冲掉。"""
    from deskling.ui import settings as settings_module

    config = config_from_dict({"ai": {"api_key": KEY, "model": "m0"}}, env={})
    real = settings_module.settings_values

    def with_a_field_the_ui_does_not_show(cfg):
        data = real(cfg)
        data["ai"]["extra_body"] = {"x": 1}  # 假装以后配置里多了这一项、界面还没跟上
        return data

    monkeypatch.setattr(settings_module, "settings_values", with_a_field_the_ui_does_not_show)
    dialog, _home, _saved = make(config=config)
    dialog.idle_sleep.setValue(60)
    assert dialog.values().ai.extra_body == {"x": 1}  # 原样带过去（没动过「额外字段」那个框）
    assert dialog.values().sleep.idle_sleep_sec == 60  # 界面上改的照改
    assert config.ai.extra_body != {"x": 1}  # 传进来的那份配置没被动过


def test_saving_one_thing_leaves_the_untouched_keys_alone(make, clean_env):
    """只改一项，别的键（包括新加的那些）落盘时和打开时一模一样。"""
    config = config_from_dict(
        {
            "behavior": {
                "quiet_hours_start": "21:00",
                "quiet_hours_end": "07:30",
                "bedtime_weekday": "22:45",
                "hourly_line_budget": 6,
                "line_dedup_enabled": False,
                "focus_mode": False,
                "return_ritual": False,
                "bedtime_enabled": False,
                "memory_enabled": False,
            },
            "sound": {"volume": 0.2},
            "pomodoro": {"work_min": 45, "break_min": 15},
        },
        env={},
    )
    dialog, home, saved = make(config=config)
    dialog.nap_chance.setValue(10)
    assert _settled(dialog) and len(saved) == 1
    behavior = read(home)["behavior"]
    assert behavior["hourly_line_budget"] == 6 and behavior["line_dedup_enabled"] is False
    assert behavior["focus_mode"] is False and behavior["return_ritual"] is False
    assert behavior["bedtime_enabled"] is False and behavior["memory_enabled"] is False
    assert (behavior["bedtime_weekday"], behavior["bedtime_weekend"]) == ("22:45", "00:30")
    assert (behavior["quiet_hours_start"], behavior["quiet_hours_end"]) == ("21:00", "07:30")
    data = read(home)
    assert data["sound"] == {"volume": 0.2, "voice": False}
    assert data["pomodoro"] == {"work_min": 45, "break_min": 15}


# ---------------------------------------------------------------- 记忆页
MEMORIES = [
    ("m1", "name", "叫我阿茶"),
    ("m2", "todo", "周五之前交周报"),
    ("m3", "preference", "喜欢喝乌龙茶"),
    ("m4", "fact", "养了一盆薄荷"),
]


class MemoryBox:
    """记忆的替身：一个列表，加两本流水账。"""

    def __init__(self, items=MEMORIES):
        self.items = list(items)
        self.forgotten = []
        self.cleared = 0

    def list(self):
        return list(self.items)

    def forget(self, memory_id):
        self.forgotten.append(memory_id)
        self.items = [item for item in self.items if item[0] != memory_id]

    def clear(self):
        self.cleared += 1
        self.items = []


def memory_dialog(make, **overrides):
    """带记忆回调的设置窗口。返回 (窗口, 主目录, 保存回调收到的内容, 替身)。"""
    box = MemoryBox()
    callbacks = dict(memories=box.list, forget_memory=box.forget, clear_memories=box.clear)
    callbacks.update(overrides)
    dialog, home, saved = make(**callbacks)
    return dialog, home, saved, box


def memory_tags(dialog):
    from PySide6.QtWidgets import QLabel

    return [
        label.text()
        for row in dialog._memory_rows
        for label in row.findChildren(QLabel)
        if label.objectName() == "tag"
    ]


def memory_texts(dialog):
    from PySide6.QtWidgets import QLabel

    return [
        label.text()
        for row in dialog._memory_rows
        for label in row.findChildren(QLabel)
        if label.objectName() != "tag"
    ]


def forget_buttons(dialog):
    from PySide6.QtWidgets import QPushButton

    return [button for row in dialog._memory_rows for button in row.findChildren(QPushButton)]


def test_memory_page_lists_what_it_remembers_with_a_kind_tag_each(make):
    dialog, _home, _saved, _box = memory_dialog(make)
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    assert memory_texts(dialog) == ["叫我阿茶", "周五之前交周报", "喜欢喝乌龙茶", "养了一盆薄荷"]
    assert len(forget_buttons(dialog)) == 4  # 每条都能单独忘掉
    assert dialog._forget_all.text() == "全部忘掉" and not dialog._forget_all.isHidden()
    assert dialog._memory_hint.text() == "只存在这台电脑上，可以随时删掉。"
    assert dialog._memory_list.isEnabled()
    assert dialog._status.text() == "改动即时生效"  # 读列表不算改动，状态条不动


def test_forgetting_one_memory_calls_back_and_refreshes_the_list(make):
    dialog, home, saved, box = memory_dialog(make)
    forget_buttons(dialog)[1].click()
    assert box.forgotten == ["m2"]
    assert memory_tags(dialog) == ["称呼", "喜好", "其他"]  # 那一行当场消失
    assert memory_texts(dialog) == ["叫我阿茶", "喜欢喝乌龙茶", "养了一盆薄荷"]
    assert dialog._status.text() == "忘掉了"
    # 记忆不在配置里：不落盘、不惊动正在运行的桌宠
    assert saved == [] and not (home / paths.CONFIG_FILE).exists()


def test_an_unknown_memory_kind_falls_back_to_other(make):
    dialog, _home, _saved, _box = memory_dialog(
        make, memories=lambda: [("m9", "secret", "不知道是什么")]
    )
    assert memory_tags(dialog) == ["其他"]


def test_an_empty_memory_list_says_so_and_hides_the_button(make):
    dialog, _home, _saved, box = memory_dialog(make, memories=lambda: [])
    assert memory_tags(dialog) == [] and memory_texts(dialog) == ["它还没记住什么。"]
    assert dialog._forget_all.isHidden()  # 没东西可忘，按钮就不露面
    dialog._on_forget_all()  # 空列表直接返回，连确认框都不弹
    assert box.cleared == 0


class FakeMessageBox:
    """确认框的替身：记下摆出来的按钮，点哪颗由 ``pick`` 说了算。

    ``pick`` 是 "cancel"（第一颗）、"confirm"（最后一颗），或者一个整数下标——
    三颗按钮的框（导出时问 Key 怎么写）按位置点。点出来的就是 addButton 交回来的那个东西。"""

    made = []  # 每次弹出来的框，按顺序
    pick = "cancel"  # cancel：点「取消」；confirm：点最后一颗
    Icon = QMessageBox.Icon  # 枚举借用真的
    ButtonRole = QMessageBox.ButtonRole

    def __init__(self, parent=None):
        self.added = []  # (文字, 角色)
        self.default = None
        self.escape = None
        FakeMessageBox.made.append(self)

    def setIcon(self, icon):
        self.icon = icon

    def setWindowTitle(self, text):
        self.title = text

    def setTextFormat(self, _format):
        pass

    def setText(self, text):
        self.text = text

    def addButton(self, text, role):
        self.added.append((text, role))
        return text

    def setDefaultButton(self, button):
        self.default = button

    def setEscapeButton(self, button):
        self.escape = button

    def exec(self):
        return 0

    def clickedButton(self):
        if isinstance(FakeMessageBox.pick, int):
            return self.added[FakeMessageBox.pick][0]
        if FakeMessageBox.pick == "confirm":
            return self.added[-1][0]
        return self.added[0][0]


def test_forget_all_asks_first_and_cancel_leaves_everything_alone(make, monkeypatch):
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module, "QMessageBox", FakeMessageBox)
    dialog, _home, _saved, box = memory_dialog(make)
    FakeMessageBox.made.clear()
    FakeMessageBox.pick = "cancel"
    dialog._forget_all.click()
    (popped,) = FakeMessageBox.made
    assert (popped.title, popped.text) == ("全部忘掉？", "它记住的这些都会删掉，删了就想不起来了。")
    assert [text for text, _role in popped.added] == ["取消", "全部忘掉"]
    # 回车和 Esc 都落在「取消」上：清空这件事要专门去点那一下
    assert popped.default == "取消" and popped.escape == "取消"
    assert box.cleared == 0
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    assert not dialog._forget_all.isHidden()


def test_forget_all_clears_only_after_the_confirm_button(make, monkeypatch):
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module, "QMessageBox", FakeMessageBox)
    dialog, _home, _saved, box = memory_dialog(make)
    FakeMessageBox.made.clear()
    FakeMessageBox.pick = "confirm"
    dialog._forget_all.click()
    assert box.cleared == 1
    assert memory_tags(dialog) == [] and memory_texts(dialog) == ["它还没记住什么。"]
    assert dialog._forget_all.isHidden()
    assert dialog._status.text() == "都忘掉了"


def test_memory_page_without_callbacks_shows_only_the_switch(make):
    from PySide6.QtWidgets import QPushButton

    dialog, _home, _saved = make()
    assert dialog._memory_list is None and dialog._forget_all is None
    memory_page = dialog._content.widget(MEMORY)
    assert not memory_page.findChildren(QPushButton)
    dialog._load_memories()  # 这些都不该炸
    dialog._on_forget("m1")
    dialog._on_forget_all()
    dialog._retranslate()
    dialog.memory.setChecked(False)
    assert dialog._memory_hint.text() == "关掉之后不再记新的事，已经记下的可以在这里删掉。"


def test_memory_page_with_only_a_list_callback(make):
    """只给了列表：能看，不能删（两颗按钮都不出）。"""
    dialog, _home, _saved = make(memories=lambda: list(MEMORIES))
    assert dialog._memory_list is not None and dialog._forget_all is None
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    assert forget_buttons(dialog) == []
    dialog._on_forget("m1")
    dialog._on_forget_all()


def test_memory_callbacks_that_fail_do_not_break_the_window(make, monkeypatch):
    from deskling.ui import settings as settings_module

    def explode(*args):
        raise OSError("磁盘只读")

    monkeypatch.setattr(settings_module, "_confirm", lambda *args: True)
    dialog, _home, _saved = make(
        memories=lambda: list(MEMORIES), forget_memory=explode, clear_memories=explode
    )
    forget_buttons(dialog)[0].click()
    assert dialog._status.text() == "没能删掉，再试一次。"
    assert len(dialog._memory_rows) == 4  # 删失败了，列表原样留着
    dialog._on_forget_all()
    assert dialog._status.text() == "没能删掉，再试一次。"
    assert len(dialog._memory_rows) == 4
    dialog.memory.setChecked(True)  # 窗口还活着，照常能用


def test_a_memory_list_that_cannot_be_read_is_reported_not_fatal(make):
    def explode():
        raise OSError("磁盘只读")

    dialog, _home, _saved = make(memories=explode)
    assert dialog._status.text() == "没能读到它记住的事。"
    assert memory_texts(dialog) == ["它还没记住什么。"]  # 读不到就当空的，窗口照常打开


def test_turning_memory_off_greys_out_the_list_and_is_saved(make, clean_env):
    dialog, home, _saved, _box = memory_dialog(make)
    dialog.memory.setChecked(False)
    assert dialog._memory_list.isEnabled() is False  # 列表整块淡下去
    assert dialog._memory_hint.text() == "关掉之后不再记新的事，已经记下的可以在这里删掉。"
    assert _settled(dialog)
    assert read(home)["behavior"]["memory_enabled"] is False
    dialog.memory.setChecked(True)
    assert dialog._memory_list.isEnabled()
    assert dialog._memory_hint.text() == "只存在这台电脑上，可以随时删掉。"


def test_memories_are_read_again_each_time_the_page_is_opened(make):
    dialog, _home, _saved, box = memory_dialog(make)
    box.items.append(("m5", "fact", "下午三点开会"))
    assert len(dialog._memory_rows) == 4  # 还没翻过去，列表没变
    dialog._content.setCurrentIndex(MEMORY)
    assert memory_texts(dialog)[-1] == "下午三点开会"  # 翻过来重新读
    box.items = []
    dialog._content.setCurrentIndex(GENERAL)
    dialog._content.setCurrentIndex(MEMORY)
    assert memory_texts(dialog) == ["它还没记住什么。"]
    assert dialog._forget_all.isHidden()


def test_a_lot_of_memories_scroll_instead_of_stretching_the_window(make):
    from deskling.ui.settings import MEMORY_LIST_MAX

    dialog, _home, _saved, _box = memory_dialog(
        make, memories=lambda: [(f"m{i}", "fact", f"第 {i} 件小事") for i in range(40)]
    )
    assert len(dialog._memory_rows) == 40
    dialog._content.setCurrentIndex(MEMORY)  # 翻到记忆页再显示：没显示过的页量不出真实宽度
    dialog.show()
    for _ in range(5):
        qapp_process_events()
    assert dialog._memory_list.width() == 408  # 640 - 侧栏 184 - 页边距 48
    assert dialog._memory_list.height() == MEMORY_LIST_MAX
    assert dialog._memory_list.verticalScrollBar().maximum() > 0  # 多出来的在框里滚
    assert dialog.height() <= 720  # 小笔记本的屏幕也放得下


def test_long_memories_wrap_instead_of_widening_the_dialog(make):
    dialog, _home, _saved, _box = memory_dialog(
        make, memories=lambda: [("m1", "fact", "这是一条很长的记忆" * 12)]
    )
    dialog._content.setCurrentIndex(MEMORY)
    dialog.show()
    for _ in range(5):
        qapp_process_events()
    assert dialog.width() == 640  # 窗口宽度不变
    assert dialog._memory_list.height() > 60  # 换行之后列表变高了，没有把文字挤成一行省略
    assert dialog._memory_list.horizontalScrollBar().maximum() == 0  # 也没有横向溢出去被裁掉
    assert dialog._memory_list.height() < 264  # 一条长记忆还用不着滚动


def test_short_memories_sit_centered_in_their_rows(make):
    """一行记忆：小牌、内容、「忘掉」各占各的，都竖着居中，谁也不被谁拉长。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    dialog, _home, _saved, _box = memory_dialog(
        # 内容要长到在任何字体的度量下都折出好几行：小牌、内容、「忘掉」三样
        # 是不是竖着居中，得在内容那一边比行高高出许多的时候才看得出来
        make,
        memories=lambda: [("m1", "fact", "这是一条很长的记忆，" * 40), ("m2", "name", "阿茶")],
    )
    dialog._content.setCurrentIndex(MEMORY)
    dialog.show()
    for _ in range(5):
        qapp_process_events()
    long_row, short_row = dialog._memory_rows
    tag = long_row.findChild(QLabel, "tag")
    text = next(label for label in long_row.findChildren(QLabel) if label.objectName() != "tag")
    button = long_row.findChild(QPushButton)
    assert text.height() > 60  # 内容折成了多行
    assert tag.height() == tag.sizeHint().height() <= 24  # 小牌还是那一枚小牌
    assert button.height() == button.sizeHint().height()
    middle = long_row.height() / 2
    assert abs(tag.y() + tag.height() / 2 - middle) <= 2  # 竖着居中
    assert abs(button.y() + button.height() / 2 - middle) <= 2
    assert short_row.height() < long_row.height()


def test_memory_page_retranslates(make):
    from deskling.core import i18n

    dialog, _home, _saved, _box = memory_dialog(make)
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert memory_tags(dialog) == ["Name", "To-do", "Likes", "Other"]
        assert dialog._forget_all.text() == "Forget all"
        assert [button.text() for button in forget_buttons(dialog)] == ["Forget"] * 4
        assert dialog._memory_hint.text() == "Kept only on this computer. Delete it anytime."
    finally:
        i18n.set_language("zh")
    dialog._retranslate()
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    assert memory_texts(dialog) == ["叫我阿茶", "周五之前交周报", "喜欢喝乌龙茶", "养了一盆薄荷"]


def test_memory_texts_line_up_under_each_other_in_every_language(make, qapp):
    """英文里 Name 比 To-do 短：小牌不统一宽度，每条记忆的内容就从不同的位置起头。"""
    from PySide6.QtWidgets import QLabel

    from deskling.core import i18n

    dialog, _home, _saved, _box = memory_dialog(make)
    dialog._content.setCurrentIndex(MEMORY)
    dialog.show()
    try:
        for kinds in (["称呼", "待办", "喜好", "其他"], ["Name", "To-do", "Likes", "Other"]):
            dialog._retranslate()
            qapp.processEvents()
            tags, texts = [], []
            for row in dialog._memory_rows:
                for label in row.findChildren(QLabel):
                    (tags if label.objectName() == "tag" else texts).append(label)
            assert [tag.text() for tag in tags] == kinds
            assert len({tag.width() for tag in tags}) == 1
            assert len({text.x() for text in texts}) == 1  # 内容那一列对得齐
            i18n.set_language("en")
    finally:
        i18n.set_language("zh")


def test_new_pages_retranslate_their_labels(make):
    from deskling.core import i18n

    dialog, _home, _saved = make()
    assert dialog.pomodoro_work.suffix() == " 分钟" and dialog.hourly_budget.suffix() == " 句"
    assert dialog.volume.accessibleName() == "音量"
    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert dialog.pomodoro_work.suffix() == " min"
        assert dialog.hourly_budget.suffix() == " lines"
        assert dialog.volume.accessibleName() == "Volume"
    finally:
        i18n.set_language("zh")


def test_switching_language_with_the_dialog_open_carries_the_rest_along(make, clean_env):
    """开着窗口换语言：语言立刻落盘，别的东西原样带走（以打开时的配置为底）。"""
    config = config_from_dict({"sound": {"volume": 0.5}, "pomodoro": {"work_min": 40}}, env={})
    dialog, home, _saved = make(config=config, muted=False)
    dialog.language.setCurrentIndex(dialog.language.findData("en"))
    data = read(home)
    assert data["ui"] == {"language": "en", "text_size": "m", "high_contrast": False}
    assert data["sound"] == {"volume": 0.5, "voice": False} and data["pomodoro"]["work_min"] == 40
    assert data["behavior"]["hourly_line_budget"] == 2
    assert data["behavior"]["bedtime_weekday"] == "23:30"


# ---------------------------------------------------------------- 这次新加的那几个回调的替身
class Extras:
    """常规页、AI 页、记忆页新加的那几个回调的替身：谁被调过都记在 ``calls`` 里。"""

    AXES = ("clingy", "lively", "tsundere")

    def __init__(self, **traits):
        self.traits = {"clingy": 0.2, "lively": -0.1, "tsundere": 0.0}
        self.traits.update(traits)
        self.calls = []
        self.chat_count = 7
        self.clear_ok = True  # 「清空」回调成不成
        self.reset_works = True  # 「调回默认」回调是不是真的把偏移抹平了
        self.reset_result = True  # 它回答的「之前有没有偏移」
        self.failures = {}  # 上一次登记没登记上的 {动作: 原因码}

    def callbacks(self):
        return dict(
            personality=self.personality,
            reset_personality=self.reset_personality,
            open_privacy=self.open_privacy,
            chat_history_count=self.chat_history_count,
            clear_chat_history=self.clear_chat_history,
            hotkeys_supported=lambda: True,
            hotkey_failures=lambda: dict(self.failures),
        )

    def personality(self):
        self.calls.append("personality")
        return dict(self.traits)

    def reset_personality(self):
        self.calls.append("reset")
        if self.reset_works:
            self.traits = dict.fromkeys(self.AXES, 0.0)
        return self.reset_result

    def open_privacy(self):
        self.calls.append("privacy")

    def chat_history_count(self):
        self.calls.append("count")
        return self.chat_count

    def clear_chat_history(self):
        self.calls.append("clear")
        if self.clear_ok:
            self.chat_count = 0
        return self.clear_ok


def full_dialog(make, config=None, **overrides):
    """把新加的回调全给上的设置窗口（新加的那几行都在），快捷键当作这个系统用得了。
    返回 (窗口, 主目录, 保存回调收到的内容, 替身)。"""
    extras = Extras()
    callbacks = extras.callbacks()
    callbacks.update(overrides)
    dialog, home, saved = make(config=config, muted=False, **callbacks)
    return dialog, home, saved, extras


def _texts(widget, name):
    """``widget`` 下面所有叫这个名字（objectName）的标签上的字。"""
    return [label.text() for label in widget.findChildren(QLabel, name)]


def _row_hint(widget):
    """控件所在那一行左边的说明小字。"""
    frame = widget.parentWidget()
    while frame is not None and frame.objectName() != "row":
        frame = frame.parentWidget()
    return frame.findChild(QLabel, "hint")


def _new_widgets(dialog):
    """这次新加的控件，和它们各在哪一页：(页下标, 控件)。"""
    widgets = [
        (GENERAL, dialog.text_size),
        (GENERAL, dialog.high_contrast),
        (GENERAL, dialog.privacy_btn),
        (HOTKEYS, dialog.hotkeys_on),
    ]
    widgets += [(HOTKEYS, edit) for edit in dialog._hotkey_edits.values()]
    widgets += [(HOTKEYS, note) for note in dialog._hotkey_notes.values()]
    widgets += [(MEMORY, bar) for bar in dialog._trait_bars.values()]
    widgets += [(MEMORY, note) for note in dialog._trait_notes.values()]
    widgets.append((MEMORY, dialog._personality_reset))
    widgets += [(AI, dialog.provider), (AI, dialog.history_label), (AI, dialog.history_clear)]
    widgets += [(AI, dialog.ai_enabled)]
    widgets += [
        (ADVANCED, dialog.import_btn),
        (ADVANCED, dialog.export_btn),
        (ADVANCED, dialog.timeout),
        (ADVANCED, dialog.max_tokens_auto),
        (ADVANCED, dialog.max_tokens),
        (ADVANCED, dialog.extra_body),
    ]
    return widgets


def _bottom_row(page):
    """这一页摆在最底下的那一行（行都是 QFrame，objectName 是 row）。"""
    rows = [row for row in page.findChildren(QFrame, "row") if not row.isHidden()]
    return max(rows, key=lambda row: row.mapTo(page, QPoint(0, 0)).y())


def _fully_shown(widget):
    """控件整个都在窗口里看得见：没藏着，也没被滚动框或窗口边沿裁掉。"""
    return widget.isVisible() and widget.visibleRegion().boundingRect() == widget.rect()


def _settle_layout(times=6):
    """让换页、改字号之后的布局落定（重排、滚动条、窗口高度都要一两轮事件）。"""
    for _ in range(times):
        qapp_process_events()


def _switch_hotkeys_on(dialog):
    """打开快捷键的开关，但不排保存（这些测试看的不是落盘）。"""
    dialog.hotkeys_on.blockSignals(True)
    dialog.hotkeys_on.setChecked(True)
    dialog.hotkeys_on.blockSignals(False)
    dialog._sync_hotkey_rows()


def _show_every_hotkey_note(dialog):
    """让快捷键五行下面的话都露出来：常占的提醒、认不出来、上次没设上、出错、系统不支持各一句。"""
    dialog._hotkey_edits["come"].setText("Ctrl+Space")
    dialog._hotkey_edits["pat"].setText("乱写")
    dialog.show_hotkey_failures({"chat": "conflict", "mute": "error", "palette": "unsupported"})


# ---------------------------------------------------------------- 常规页：字号与高对比
def _text_size_saver():
    """学应用层：保存回调里先把全局字号换成新存的那一档。返回 (记账, 给窗口的回调)。"""
    saved = []

    def on_save(cfg, is_muted):
        fonts.set_text_size(cfg.ui.text_size)
        saved.append((cfg, is_muted))

    return saved, on_save


def test_text_size_comes_in_three_steps_and_the_middle_is_the_default(make):
    dialog, _home, _saved = make(muted=False)
    assert [dialog.text_size.itemText(i) for i in range(3)] == ["小", "中", "大"]
    assert dialog.text_size.currentData() == "m" and fonts.text_factor() == 1.0
    dialog.text_size.setCurrentIndex(dialog.text_size.findData("l"))
    assert dialog.values().ui.text_size == "l"


def test_text_size_choice_is_saved_and_the_window_follows_at_once(make, clean_env):
    saved, on_save = _text_size_saver()
    dialog, home, _ = make(muted=False, on_save=on_save)
    edit = dialog._hotkey_edits["come"]
    assert dialog.font().pointSize() == 13 and edit.font().pixelSize() == 13
    # 字号按倍数取整：13 × 1.17 → 15，13 × 0.9 → 12
    for step, (data, size) in enumerate((("l", 15), ("s", 12), ("m", 13)), start=1):
        dialog.text_size.setCurrentIndex(dialog.text_size.findData(data))
        assert len(saved) == step, "换字号不进防抖，立刻落盘"
        assert read(home)["ui"] == {"language": "auto", "text_size": data, "high_contrast": False}
        assert fonts.text_factor() == fonts.TEXT_SCALES[data]
        assert dialog.font().pointSize() == size, "窗口自己的字跟着换"
        assert edit.font().pixelSize() == size, "输入框（样式表给的字号）也跟着换"
        assert f"font-size: {fonts.scaled(12)}px" in dialog._status.styleSheet()
        assert f"font-size: {fonts.scaled(12)}px" in dialog._hotkey_notes["come"].styleSheet()
        assert f"font-size: {fonts.scaled(13)}px" in dialog.styleSheet()


def test_a_text_size_nobody_knows_falls_back_to_the_middle(make, clean_env):
    dialog, home, _saved = make(
        config=config_from_dict({"ui": {"text_size": "巨大", "language": "zh"}}, env={}),
        muted=False,
    )
    assert dialog.text_size.currentData() == "m"
    dialog.idle_sleep.setValue(0)
    assert _settled(dialog)
    assert read(home)["ui"] == {"language": "zh", "text_size": "m", "high_contrast": False}


def test_high_contrast_is_saved_and_comes_back_on(make, clean_env):
    dialog, home, saved = make(muted=False)
    assert dialog.high_contrast.isChecked() is False
    dialog.high_contrast.setChecked(True)
    assert _settled(dialog) and len(saved) == 1
    assert read(home)["ui"] == {"language": "auto", "text_size": "m", "high_contrast": True}
    again, _home, _saved = make(config=config_from_dict(read(home), env={}), muted=False)
    assert again.high_contrast.isChecked() and again.text_size.currentData() == "m"


def test_refreshing_the_text_size_from_outside_reaches_old_and_new_controls(make):
    """窗口开着，外面（应用层）调 fonts.refresh_text：旧控件、新控件、样式表都要跟着换。"""
    dialog, _home, _saved, _extras = full_dialog(make)
    notes = [dialog._status, dialog._hotkey_notes["pat"], dialog._trait_notes["clingy"]]
    old = [dialog.api_key, dialog.model, dialog.update_btn, dialog.language]
    new = [dialog.text_size, dialog.provider, dialog._hotkey_edits["chat"], dialog.history_clear]
    names = [label for label, _axis, _pos in dialog._trait_names]
    for data, size in (("l", 15), ("s", 12), ("m", 13)):
        before = fonts.set_text_size(data)
        fonts.refresh_text(dialog, before)
        _settle_layout()
        assert dialog.font().pointSize() == size
        assert f"font-size: {fonts.scaled(13)}px" in dialog.styleSheet()
        for label in notes:
            assert f"font-size: {fonts.scaled(12)}px" in label.styleSheet()
        for widget in old + new:
            assert widget.font().pixelSize() == fonts.scaled(13), widget
        for label in names:
            assert label.font().pixelSize() == fonts.scaled(13), "没单独设过字体的，跟着窗口走"
    assert dialog._status.styleSheet() == f"color: #9a9188; font-size: {fonts.scaled(12)}px;"


def test_enter_in_a_text_field_only_commits_the_text(make, qtbot):
    """窗口里没有「确定」：在输入框里按回车，只该提交这一格，不能顺手点掉哪个按钮。"""
    clicked = []
    dialog, _home, _saved, _extras = full_dialog(make)
    for button in dialog.findChildren(QPushButton):
        button.clicked.connect(lambda _checked=False, text=button.text(): clicked.append(text))
    _switch_hotkeys_on(dialog)  # 快捷键的输入框要开了开关才能编辑
    dialog.show()
    for page_no, field in (
        (HOTKEYS, dialog._hotkey_edits["come"]),
        (AI, dialog.model),
        (AI, dialog.api_base),
    ):
        dialog._content.setCurrentIndex(page_no)
        _settle_layout()
        field.setFocus()
        assert field.hasFocus()
        qtbot.keyPress(field, Qt.Key.Key_Return)
    assert clicked == []
    assert not any(button.isDefault() for button in dialog.findChildren(QPushButton))


# ---------------------------------------------------------------- 三档字号下：画得出来、裁不掉
@pytest.mark.parametrize("size", ["s", "m", "l"])
def test_every_page_renders_and_the_new_controls_are_never_clipped(make, monkeypatch, size):
    """三档字号下十页都画得出来；新加的控件滚到跟前之后整个都在窗口里，没被裁掉。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    monkeypatch.setitem(settings_module.TAKEN_SHORTCUTS, platform.platform_name(), ("Ctrl+Space",))
    fonts.set_text_size(size)
    dialog, _home, _saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)
    _show_every_hotkey_note(dialog)
    dialog.show()
    for index in range(10):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        assert not dialog.grab().isNull(), f"第 {index} 页画不出来"
        assert dialog.height() <= dialog._screen_cap(), "窗口不许超出屏幕"
    for page_no, widget in _new_widgets(dialog):
        dialog._content.setCurrentIndex(page_no)
        dialog._content.widget(page_no).ensureWidgetVisible(widget)
        _settle_layout()
        assert _fully_shown(widget), f"{size} 档、第 {page_no} 页有控件被窗口裁掉"


def test_on_a_tall_screen_a_whole_page_shows_at_once_and_nothing_is_cut(make, monkeypatch):
    """屏幕够高：窗口跟着页面长，不用滚就整页都在，新加的控件一个都不缺。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    monkeypatch.setitem(settings_module.TAKEN_SHORTCUTS, platform.platform_name(), ("Ctrl+Space",))
    monkeypatch.setattr(SettingsDialog, "_screen_cap", lambda self: 2400)
    fonts.set_text_size("l")
    dialog, _home, _saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)
    _show_every_hotkey_note(dialog)
    dialog.show()
    for index in range(10):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        assert dialog._content.widget(index).verticalScrollBar().maximum() == 0, (
            "放得下却留着滚动条"
        )
        for page_no, widget in _new_widgets(dialog):
            if page_no == index:
                assert _fully_shown(widget), f"第 {index} 页有控件被窗口裁掉"


def test_on_a_small_screen_long_pages_scroll_inside_the_window(make, monkeypatch):
    """屏幕不够高（当成 500 高）：窗口不超出屏幕，长的页在页里滚，滚到底最后一行完整
    看得见；短的页窗口收回去，不留一条没用的滚动的地方。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    # 上限要压得比常见的小屏矮不少：各平台的字体高矮差一截，压得不够低的话，
    # 在行高最紧的字体下长的页刚好只超出几个像素，连最底下一行都裁不到，测不出滚
    monkeypatch.setattr(SettingsDialog, "_screen_cap", lambda self: 420)
    fonts.set_text_size("l")
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog.show()
    # 哪几页比屏幕上限高，现场量：字体的行高各平台差一截，硬编码页号会跟着翻。
    # 大字号下有页高、有页矮，两组都不该是空的——不然这测试就测不到两头了
    tall = set()
    for index in range(10):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        if dialog._content.widget(index).verticalScrollBar().maximum() > 0:
            tall.add(index)
    assert tall and tall != set(range(10)), "大字号下该有放得下的页，也有放不下要滚的页"
    for index in range(10):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        scroll = dialog._content.widget(index)
        assert (scroll.verticalScrollBar().maximum() > 0) is (index in tall), f"第 {index} 页"
        assert dialog.height() <= dialog._screen_cap()
        if index in tall:
            assert dialog.height() == dialog._screen_cap(), "比屏幕高就顶到屏幕，多出来的滚"
    for index in sorted(tall):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        scroll = dialog._content.widget(index)
        bottom = _bottom_row(dialog._pages[index])
        assert not _fully_shown(bottom), "一开始最底下那行在屏幕外"
        scroll.ensureWidgetVisible(bottom)
        _settle_layout()
        assert _fully_shown(bottom), f"第 {index} 页滚到底还有控件被裁掉"
        for page_no, widget in _new_widgets(dialog):
            if (
                page_no == index and widget.isVisible()
            ):  # 没显示出来的（快捷键的校验注）不占地方，不用看
                scroll.ensureWidgetVisible(widget)
                _settle_layout()
                assert _fully_shown(widget), f"第 {index} 页有控件被窗口裁掉"


def test_on_a_laptop_screen_every_page_fits_at_the_default_size(make, monkeypatch):
    """13 寸笔记本那种屏幕（上下留完只剩 704）：默认字号下十页都不用滚，整页一屏看得见。
    大字号下长的页才在页里滚，窗口也不会超出屏幕。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    monkeypatch.setattr(SettingsDialog, "_screen_cap", lambda self: 704)
    monkeypatch.setitem(settings_module.TAKEN_SHORTCUTS, platform.platform_name(), ("Ctrl+Space",))
    dialog, _home, _saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)  # 开关开着、三行下面的话都露出来，是快捷键页最高的时候
    _show_every_hotkey_note(dialog)
    dialog.show()
    for index in range(10):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        assert dialog._content.widget(index).verticalScrollBar().maximum() == 0, f"第 {index} 页"
    assert dialog.height() < dialog._screen_cap(), "常规页还留着余地，往后加一行两行也不用滚"


def test_the_window_is_never_shorter_than_its_sidebar(make, monkeypatch):
    """窗口高度跟着当前页走，但矮不过侧栏自己（小像 + 十个分类）：矮了，分类行会被压扁。
    默认字号下最矮的几页正好卡在窗口下限上；大字号下侧栏更高，窗口跟着它长。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    for size in ("s", "m", "l"):
        fonts.set_text_size(size)
        dialog, _home, _saved, _extras = full_dialog(make)
        dialog.show()
        side = dialog._side
        for index in range(10):
            dialog._content.setCurrentIndex(index)
            _settle_layout()
            assert side.height() >= side.sizeHint().height(), (
                f"{size} 号字、第 {index} 页：窗口矮过了侧栏"
            )
            assert dialog.height() <= dialog._screen_cap(), (
                f"{size} 号字、第 {index} 页：窗口超出了屏幕"
            )
            for button in dialog._nav_buttons:
                assert button.height() == button.sizeHint().height(), (
                    f"{size} 号字、第 {index} 页：分类行被压扁"
                )
                assert side.rect().contains(button.geometry()), (
                    f"{size} 号字、第 {index} 页：分类行伸出了侧栏"
                )
        dialog.close()


# ---------------------------------------------------------------- 快捷键页
def test_hotkey_rows_show_what_is_saved_and_wait_for_the_switch(make):
    config = config_from_dict(
        {"hotkeys": {"enabled": True, "come": "Ctrl+Shift+F1", "pat": "", "chat": "Ctrl+Alt+9"}},
        env={},
    )
    dialog, _home, _saved, _extras = full_dialog(make, config=config)
    assert dialog.hotkeys_on.isChecked()
    assert [dialog._hotkey_edits[a].text() for a in ("come", "pat", "chat")] == [
        "Ctrl+Shift+F1",
        "",
        "Ctrl+Alt+9",
    ]
    assert dialog._hotkey_edits["pat"].placeholderText() == "不设"
    assert all(edit.isEnabled() for edit in dialog._hotkey_edits.values())
    assert dialog.values().hotkeys.enabled is True
    assert (dialog.values().hotkeys.come, dialog.values().hotkeys.pat) == ("Ctrl+Shift+F1", "")

    dialog.hotkeys_on.setChecked(False)
    assert not any(edit.isEnabled() for edit in dialog._hotkey_edits.values())
    assert dialog.values().hotkeys.enabled is False
    dialog._hotkey_edits["come"].setText("乱写")
    dialog._on_hotkey_edited()
    assert dialog._hotkey_notes["come"].isHidden(), "开关关着，连校验都不做"
    dialog.hotkeys_on.setChecked(True)
    assert dialog._hotkey_notes["come"].text() == "这个组合键的写法认不出来"


def test_the_switch_starts_off_and_the_section_says_what_will_happen(make):
    dialog, _home, _saved, _extras = full_dialog(make)
    page = dialog._pages[HOTKEYS]
    assert dialog.hotkeys_on.isChecked() is False, "登记了的组合键别的程序就用不了，所以默认关"
    assert not any(edit.isEnabled() for edit in dialog._hotkey_edits.values())
    assert "全局快捷键" in _texts(page, "sect")
    assert _row_hint(dialog.hotkeys_on).text() == "打开后，别的程序就用不了这几个组合键。"
    assert "像 Ctrl+Alt+Shift+D 这样写；留空就是不为这个动作设快捷键。" in _texts(page, "hint")
    assert [edit.accessibleName() for edit in dialog._hotkey_edits.values()] == [
        "叫它过来",
        "摸一下",
        "和它聊天",
        "静音 / 不静音",
        "命令面板",
    ]


def test_hotkeys_are_saved_as_typed_and_a_blank_field_means_none(make, clean_env):
    dialog, home, _saved, _extras = full_dialog(make)
    dialog.hotkeys_on.setChecked(True)
    dialog._hotkey_edits["pat"].setText("Ctrl+Shift+P")
    dialog._hotkey_edits["chat"].setText("")
    dialog._on_hotkey_edited()
    assert _settled(dialog)
    assert read(home)["hotkeys"] == {
        "enabled": True,
        "come": "Ctrl+Alt+Shift+D",
        "pat": "Ctrl+Shift+P",
        "chat": "",
        "mute": "Ctrl+Alt+Shift+M",
        "palette": "Ctrl+Alt+Shift+K",
        "ignore_fullscreen": True,
    }


def test_a_hotkey_is_committed_on_enter(make, clean_env, qtbot):
    dialog, home, saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)
    edit = dialog._hotkey_edits["come"]
    edit.clear()
    qtbot.keyClicks(edit, "Ctrl+Shift+K")
    assert not dialog._save_timer.isActive(), "打字打到一半不校验、不落盘"
    assert saved == [] and not (home / paths.CONFIG_FILE).exists()
    qtbot.keyPress(edit, Qt.Key.Key_Return)
    assert _settled(dialog) and len(saved) == 1
    assert read(home)["hotkeys"] == {
        "enabled": True,
        "come": "Ctrl+Shift+K",
        "pat": "Ctrl+Alt+Shift+P",
        "chat": "Ctrl+Alt+Shift+C",
        "mute": "Ctrl+Alt+Shift+M",
        "palette": "Ctrl+Alt+Shift+K",
        "ignore_fullscreen": True,
    }


def test_a_hotkey_is_committed_when_the_field_loses_focus(make, clean_env, qtbot, qapp):
    """写到一半点别处去（或者 Tab 走）：这一格才算改完，这时候才落盘。"""
    dialog, home, saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)
    dialog.show()
    _settle_layout()
    edit = dialog._hotkey_edits["pat"]
    edit.setFocus()
    assert edit.hasFocus()
    finished = []
    edit.editingFinished.connect(lambda: finished.append(edit.text()))
    edit.selectAll()  # 全选了再敲：新写的把原来的组合键盖掉
    qtbot.keyClicks(edit, "Ctrl+Shift+J")
    assert finished == [] and saved == []
    dialog.language.setFocus()  # 焦点挪到同一页的别的控件上
    qapp.processEvents()
    assert finished == ["Ctrl+Shift+J"]
    assert _settled(dialog) and len(saved) == 1
    assert read(home)["hotkeys"]["pat"] == "Ctrl+Shift+J"


def test_an_unreadable_hotkey_is_flagged_and_never_written(make, clean_env, qtbot):
    dialog, home, _saved, _extras = full_dialog(make)
    dialog.hotkeys_on.setChecked(True)
    assert _settled(dialog)
    edit = dialog._hotkey_edits["come"]
    note = dialog._hotkey_notes["come"]
    for text in ("乱写", "Shift+A", "Ctrl+", "Ctrl+Alt+Enter"):
        edit.setText(text)
        qtbot.keyPress(edit, Qt.Key.Key_Return)
        assert _settled(dialog)
        assert note.text() == "这个组合键的写法认不出来" and not note.isHidden(), text
        assert "#b4433a" in note.styleSheet(), "写法有问题：警示红"
        assert read(home)["hotkeys"]["come"] == "Ctrl+Alt+Shift+D", "认不出的写法不写进去"
        assert read(home)["hotkeys"]["enabled"] is True, "别的不受影响，照存"
    edit.setText("")
    qtbot.keyPress(edit, Qt.Key.Key_Return)
    assert _settled(dialog)
    assert note.isHidden(), "留空就是不为这个动作设快捷键"
    assert read(home)["hotkeys"]["come"] == ""


def test_two_actions_on_the_same_hotkey_are_both_flagged(make):
    dialog, _home, _saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)
    dialog._hotkey_edits["pat"].setText("ctrl+alt+shift+d")  # 大小写不一样也是同一个组合键
    dialog._on_hotkey_edited()
    for action in ("come", "pat"):
        note = dialog._hotkey_notes[action]
        assert note.text() == "和别的动作用了同一个组合键" and not note.isHidden()
        assert "#b4433a" in note.styleSheet()
    assert dialog._hotkey_notes["chat"].isHidden()
    assert dialog.values().hotkeys.pat == "ctrl+alt+shift+d", "写法合法，照存，只提醒"


def test_on_a_system_without_global_hotkeys_the_rows_grey_out_and_it_says_why(make):
    dialog, _home, _saved, _extras = full_dialog(make, hotkeys_supported=lambda: False)
    assert dialog.hotkeys_on.isEnabled() is False and dialog.hotkeys_on.isChecked() is False
    assert _row_hint(dialog.hotkeys_on).text() == "这个系统上用不了快捷键"
    assert not any(edit.isEnabled() for edit in dialog._hotkey_edits.values())
    assert dialog.values().hotkeys.enabled is False
    dialog.show_hotkey_failures({"come": "conflict"})  # 用不了的系统上更不该冒出一句没设上
    assert all(note.isHidden() for note in dialog._hotkey_notes.values())


def test_whether_hotkeys_work_is_asked_of_the_platform_when_nobody_says(make, monkeypatch):
    asked = []
    monkeypatch.setattr(platform, "hotkey_supported", lambda: asked.append(1) or True)
    dialog, _home, _saved = make()
    assert asked == [1] and dialog.hotkeys_on.isEnabled()
    monkeypatch.setattr(platform, "hotkey_supported", lambda: 1 / 0)
    dialog, _home, _saved = make()
    assert dialog.hotkeys_on.isEnabled() is False, "问不出来当不能，窗口照常打开"


@pytest.mark.parametrize(
    "system, taken, same_thing",
    [
        ("macos", "Ctrl+Space", "ctrl + space"),
        ("macos", "Cmd+Shift+4", "Command+Shift+4"),
        ("windows", "Win+D", "win + d"),
        ("windows", "Win+Shift+S", "Super+Shift+S"),
        ("linux", "Win+D", "Win+D"),
    ],
)
def test_shortcuts_the_system_often_uses_are_mentioned_but_not_blocked(
    make, monkeypatch, system, taken, same_thing
):
    monkeypatch.setenv("DESKLING_PLATFORM", system)
    dialog, _home, _saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)
    edit = dialog._hotkey_edits["come"]
    note = dialog._hotkey_notes["come"]
    edit.setText(taken)
    dialog._on_hotkey_edited()
    if system == "linux":
        assert note.isHidden(), "Linux 上没有这份清单"
    else:
        assert note.text() == "系统或别的程序常占着这个组合键，可能按了没反应。"
        assert "#9a9188" in note.styleSheet(), "不拦着：说明灰，不是警示红"
        edit.setText(same_thing)
        dialog._on_hotkey_edited()
        assert not note.isHidden(), "写法不一样也是同一个组合键"
    edit.setText("Ctrl+Alt+Shift+X")  # 不和任何默认组合键相干的一个键
    dialog._on_hotkey_edited()
    assert note.isHidden()
    assert dialog.values().hotkeys.come == "Ctrl+Alt+Shift+X", "常被占着的组合键照样能存"


def test_registration_failures_are_shown_under_their_rows(make, qtbot):
    dialog, _home, _saved, _extras = full_dialog(
        make, hotkey_failures=lambda: {"come": "conflict", "pat": "bogus", "chat": "error"}
    )
    _switch_hotkeys_on(dialog)
    notes = dialog._hotkey_notes
    assert notes["come"].text() == "这个组合键已经被占用了"
    assert notes["pat"].text() == "这个组合键没设上，换一个试试", "不认识的原因码按出错说"
    assert notes["chat"].text() == "这个组合键没设上，换一个试试"
    assert all(
        note.isHidden() and "rowNote" not in (note.styleSheet() or "")
        for key, note in notes.items()
        if key not in ("come", "pat", "chat")
    ), "没设上的那几个动作只在自己那行下面说一句"
    assert all(
        not notes[a].isHidden() and "#b4433a" in notes[a].styleSheet()
        for a in ("come", "pat", "chat")
    ), "设上的那一句在自己那行下面红着；没写原因的动作不出声"

    dialog.show_hotkey_failures({"pat": "unsupported"})
    assert notes["come"].isHidden(), "这次登记上了，之前那句话收回去"
    assert notes["pat"].text() == "这个系统上用不了快捷键"
    dialog.show_hotkey_failures({"forget": "error"})  # 不是这三个动作的，不认
    assert all(note.isHidden() for note in notes.values())
    dialog.show_hotkey_failures({})
    assert all(note.isHidden() for note in notes.values())

    # 写法认不出比「上次没设上」更要紧，先说它；这一行一动字，老的原因就过期了
    dialog.show_hotkey_failures({"come": "conflict"})
    dialog._hotkey_edits["come"].setText("乱写")
    dialog._on_hotkey_edited()
    assert notes["come"].text() == "这个组合键的写法认不出来"
    dialog.show_hotkey_failures({"pat": "conflict"})
    pat = dialog._hotkey_edits["pat"]
    pat.clear()
    qtbot.keyClicks(pat, "Ctrl+Shift+K")
    assert notes["pat"].isHidden(), "换了组合键，上一回没设上的事就过去了"
    assert dialog._hotkey_failures == {}


def test_saving_clears_registration_failures_the_app_did_not_report_again(make, clean_env):
    """应用层每回保存都会重新登记，没登记上的再用 show_hotkey_failures 说一遍。
    它没再说，就是这次成了：窗口不留着过期的「没设上」。"""
    dialog, home, saved, _extras = full_dialog(make, hotkey_failures=lambda: {"come": "conflict"})
    dialog.hotkeys_on.setChecked(True)
    assert not dialog._hotkey_notes["come"].isHidden()
    assert _settled(dialog) and len(saved) == 1
    assert dialog._hotkey_notes["come"].isHidden()


def test_failures_the_app_reports_while_saving_stay(make, clean_env):
    calls = []

    def on_save(cfg, is_muted):
        calls.append(cfg)
        dialog.show_hotkey_failures({"chat": "conflict"})

    dialog, home, _saved, _extras = full_dialog(make, on_save=on_save)
    dialog.hotkeys_on.setChecked(True)
    assert _settled(dialog) and len(calls) == 1
    assert dialog._hotkey_notes["chat"].text() == "这个组合键已经被占用了"


# ---------------------------------------------------------------- 常规页：隐私
def test_privacy_button_opens_the_privacy_center(make):
    dialog, _home, _saved, extras = full_dialog(make)
    assert dialog.privacy_btn.text() == "隐私中心"
    row = dialog.privacy_btn.parentWidget().parentWidget()
    assert [label.text() for label in row.findChildren(QLabel)] == [
        "隐私",
        "它知道我什么、想删就删。都在这台电脑上。",
    ]
    dialog.privacy_btn.click()
    assert extras.calls.count("privacy") == 1


def test_privacy_row_is_left_out_without_a_way_to_open_it(make):
    dialog, _home, _saved = make()
    assert "隐私中心" not in [button.text() for button in dialog.findChildren(QPushButton)]
    assert not hasattr(dialog, "privacy_btn")


def test_a_privacy_center_that_fails_to_open_is_reported(make):
    def explode():
        raise OSError("打不开")

    dialog, _home, _saved, _extras = full_dialog(make, open_privacy=explode)
    dialog.privacy_btn.click()
    assert dialog._status.text() == "隐私中心没能打开。"
    dialog.idle_sleep.setValue(0)
    assert _settled(dialog), "窗口照常能用"


# ---------------------------------------------------------------- AI 页：服务商
PRESET_ADDRESSES = {preset.id: preset.base_url for preset in providers.PROVIDERS}
NOWHERE = "https://llm.example.invalid/v1/chat/completions"  # 哪家预设都对不上的地址
CLOUD_KEY_HINT = "不填也能用，只是不能对话、台词不会每天换。"
LOCAL_KEY_HINT = "本地模型不用 Key，对话不出这台电脑。"


def test_the_provider_dropdown_lists_the_presets_and_ends_with_custom(make):
    dialog, _home, _saved = make(muted=False)
    assert [dialog.provider.itemData(i) for i in range(dialog.provider.count())] == [
        "zhipu",
        "deepseek",
        "moonshot",
        "qwen",
        "openai",
        "ollama",
        "lmstudio",
        "custom",
    ]
    # 每一家的名字和它那一项对得上：名字是按项的下标换的，错一位就是另一家的名字
    assert [dialog.provider.itemText(i) for i in range(dialog.provider.count())] == [
        "智谱",
        "DeepSeek",
        "月之暗面",
        "通义千问",
        "OpenAI",
        "Ollama",
        "LM Studio",
        "自定义",
    ]
    assert dialog.provider.currentText() == "智谱", "默认的接口地址就是智谱的"
    assert dialog.provider.currentData() == "zhipu"
    assert dialog._key_hint.text() == CLOUD_KEY_HINT


def test_picking_a_provider_fills_in_its_address_and_model(make, clean_env):
    dialog, home, _saved = make(muted=False)
    dialog.provider.setCurrentIndex(dialog.provider.findData("deepseek"))
    assert dialog.api_base.text() == PRESET_ADDRESSES["deepseek"]
    assert dialog.model.text() == "deepseek-chat"
    assert _settled(dialog)
    assert read(home)["ai"]["provider"] == "deepseek"
    assert read(home)["ai"]["model"] == "deepseek-chat"
    dialog.provider.setCurrentIndex(dialog.provider.findData("custom"))
    assert dialog.api_base.text() == PRESET_ADDRESSES["deepseek"], "选「自定义」不动框里的字"
    assert dialog.model.text() == "deepseek-chat"
    # 哪家服务商以写进去的地址为准（读配置时也是这么认的）：地址没改，存下来的还是这家
    assert dialog.values().ai.provider == "deepseek"


def test_a_local_provider_needs_no_key(make, clean_env):
    dialog, home, _saved = make(config=config_from_dict({}, env={}), muted=False)  # 没填 Key
    assert dialog._key_hint.text() == CLOUD_KEY_HINT and dialog.values().ai.configured is False
    dialog.provider.setCurrentIndex(dialog.provider.findData("ollama"))
    assert dialog.api_base.text() == PRESET_ADDRESSES["ollama"]
    assert dialog.model.text() == "qwen2.5:3b"
    assert dialog._key_hint.text() == LOCAL_KEY_HINT
    assert dialog.values().ai.configured is True, "本地模型：没有 Key 也能用"
    assert _settled(dialog) and read(home)["ai"]["provider"] == "ollama"
    dialog.provider.setCurrentIndex(dialog.provider.findData("lmstudio"))
    assert dialog.api_base.text() == PRESET_ADDRESSES["lmstudio"]
    assert dialog.model.text() == "qwen2.5:3b", "LM Studio 的模型看本机装了哪个：框里留着原来的"


def test_an_address_no_preset_knows_turns_the_dropdown_back_to_custom(make, clean_env):
    dialog, home, _saved = make(muted=False)
    dialog.api_base.setText(NOWHERE)
    assert dialog.provider.currentData() == "custom"
    assert dialog._key_hint.text() == CLOUD_KEY_HINT, "不是本机的地址，说法换回来"
    dialog.api_base.editingFinished.emit()
    assert _settled(dialog)
    data = read(home)["ai"]
    assert (data["provider"], data["api_base"], data["model"]) == ("custom", NOWHERE, "m0")
    dialog.api_base.setText(PRESET_ADDRESSES["deepseek"] + "/")  # 结尾多一个斜杠也算同一家
    assert dialog.provider.currentData() == "deepseek"
    dialog.api_base.setText("http://127.0.0.1:8080/v1/chat/completions")  # 本地模型换了端口
    assert dialog.provider.currentData() == "custom", "不是哪家预设，可还是本机的"
    assert dialog._key_hint.text() == LOCAL_KEY_HINT
    dialog.api_base.clear()
    assert dialog.provider.currentData() == "custom" and dialog._key_hint.text() == CLOUD_KEY_HINT


def test_a_saved_address_no_preset_knows_opens_as_custom(make):
    data = {"api_base": NOWHERE, "api_key": KEY, "model": "m0"}
    dialog, _home, _saved = make(config=config_from_dict({"ai": data}, env={}), muted=False)
    assert dialog.provider.currentData() == "custom" and dialog.api_base.text() == NOWHERE
    # 存了哪家、没存地址和模型：打开时摆出来的就是这家预设的
    data = {"provider": "qwen", "api_key": KEY}
    dialog, _home, _saved = make(config=config_from_dict({"ai": data}, env={}), muted=False)
    assert dialog.provider.currentData() == "qwen"
    assert (
        dialog.api_base.text() == PRESET_ADDRESSES["qwen"] and dialog.model.text() == "qwen-turbo"
    )


# ---------------------------------------------------------------- AI 页：对话记录
def _confirm_boxes(monkeypatch):
    """确认框换成替身（点哪颗由 FakeMessageBox.pick 说了算）。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module, "QMessageBox", FakeMessageBox)
    FakeMessageBox.made.clear()
    FakeMessageBox.pick = "cancel"  # 没专门说的就是点「取消」


def test_the_chat_history_line_counts_what_is_on_this_computer(make):
    dialog, _home, _saved, extras = full_dialog(make)
    assert dialog.history_label.text() == "对话记录只存在这台电脑上（7 条）"
    assert dialog.history_clear.text() == "清空" and dialog.history_clear.isEnabled()
    extras.chat_count = 0
    dialog.show()  # 每次露面重新数一遍
    assert dialog.history_label.text() == "对话记录只存在这台电脑上（0 条）"
    assert dialog.history_clear.isEnabled() is False, "一条都没有就没得可清"
    assert extras.calls.count("count") == 2


def test_clearing_the_chat_history_asks_first_and_cancel_keeps_it(make, monkeypatch):
    _confirm_boxes(monkeypatch)
    dialog, _home, _saved, extras = full_dialog(make)
    FakeMessageBox.pick = "cancel"
    dialog.history_clear.click()
    (popped,) = FakeMessageBox.made
    assert (popped.title, popped.text) == (
        "清空对话记录？",
        "它和你聊过的都会删掉，删了就想不起来了。",
    )
    assert [text for text, _role in popped.added] == ["取消", "清空"]
    assert popped.default == "取消" and popped.escape == "取消", "回车和 Esc 都落在「取消」上"
    assert "clear" not in extras.calls
    assert dialog.history_label.text().endswith("（7 条）") and dialog.history_clear.isEnabled()
    assert dialog._status.text() == "改动即时生效"


def test_clearing_the_chat_history_clears_only_after_the_confirm_button(make, monkeypatch):
    _confirm_boxes(monkeypatch)
    dialog, home, saved, extras = full_dialog(make)
    FakeMessageBox.pick = "confirm"
    dialog.history_clear.click()
    assert extras.calls.count("clear") == 1
    assert dialog.history_label.text() == "对话记录只存在这台电脑上（0 条）"
    assert dialog.history_clear.isEnabled() is False
    assert dialog._status.text() == "对话记录清空了"
    assert saved == [] and not (home / paths.CONFIG_FILE).exists(), "记录不在配置里：不落盘"


def test_a_chat_history_that_cannot_be_cleared_is_reported(make, monkeypatch):
    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"
    dialog, _home, _saved, extras = full_dialog(make)
    extras.clear_ok = False
    dialog.history_clear.click()
    assert dialog._status.text() == "对话记录没能清空，再试一次。"
    assert dialog.history_label.text().endswith("（7 条）") and dialog.history_clear.isEnabled()

    def explode():
        raise OSError("磁盘只读")

    dialog, _home, _saved, _extras = full_dialog(make, clear_chat_history=explode)
    dialog.history_clear.click()
    assert dialog._status.text() == "对话记录没能清空，再试一次。"
    dialog.daily_lines.setChecked(False)  # 窗口还活着，照常能用


def test_a_chat_history_that_cannot_be_counted_says_so(make):
    def explode():
        raise OSError("磁盘只读")

    dialog, _home, _saved, _extras = full_dialog(make, chat_history_count=explode)
    assert dialog.history_label.text() == "没能数出对话记录有几条。"
    assert dialog.history_clear.isEnabled(), "数不出来的时候留着：清不成它会说"


def test_the_chat_history_line_needs_a_way_to_count(make):
    """数条数的办法没给，这一行就不出：只给「清空」也不出，不知道清的是什么。"""
    dialog, _home, _saved = make()
    assert not hasattr(dialog, "history_label")
    dialog._refresh_chat_history()  # 不该炸
    dialog, _home, _saved = make(clear_chat_history=lambda: True)
    assert not hasattr(dialog, "history_label")
    dialog, _home, _saved = make(chat_history_count=lambda: 3)  # 只能看：没有「清空」
    assert dialog.history_label.text() == "对话记录只存在这台电脑上（3 条）"
    assert dialog.history_clear is None


# ---------------------------------------------------------------- 记忆页：性格
def _bar_values(dialog):
    return [dialog._trait_bars[axis].value() for axis in Extras.AXES]


def _trait_notes(dialog):
    return [dialog._trait_notes[axis].text() for axis in Extras.AXES]


def _unreadable(*_args):
    raise OSError("磁盘只读")


def test_the_personality_section_shows_three_bars_between_their_two_ends(make):
    dialog, _home, _saved, extras = full_dialog(make)
    bars, notes = dialog._trait_bars, dialog._trait_notes
    assert list(bars) == ["clingy", "lively", "tsundere"]
    assert _bar_values(dialog) == pytest.approx([0.8, -0.4, 0.0])  # 0.2 / 0.25、-0.1 / 0.25
    assert [label.text() for label, _axis, _pos in dialog._trait_names] == [
        "黏人",
        "独立",
        "活泼",
        "安静",
        "傲娇",
        "直率",
    ]
    assert _trait_notes(dialog) == ["偏黏人", "偏安静", "还看不出来"]
    clingy, lively, tsundere = bars.values()
    assert clingy.dot_x() > clingy.width() / 2 > lively.dot_x(), "正偏移往右，负的往左"
    assert tsundere.dot_x() == tsundere.width() / 2
    assert "性格" in _texts(dialog._pages[MEMORY], "sect")
    assert not dialog._personality_section.isHidden() and dialog._personality_unread.isHidden()
    assert dialog._personality_reset.text() == "调回默认" and dialog._personality_reset.isEnabled()
    assert dialog._personality_hint.text() == (
        "处久了会慢慢显出一点偏向：以周计，主要看你们怎么相处，没有哪边更好。"
    )

    # 越界的值夹到两端：圆点停在条的头尾，不出条；认不得的值当没偏
    extras.traits.update(clingy=9.0, lively=-9.0)
    dialog._refresh_personality()
    assert _bar_values(dialog) == [1.0, -1.0, 0.0]
    assert _trait_notes(dialog) == ["偏黏人", "偏安静", "还看不出来"]
    for bar in bars.values():
        assert BAR_DOT / 2 - 0.01 <= bar.dot_x() <= bar.width() - BAR_DOT / 2 + 0.01
    extras.traits["clingy"] = "很黏"
    dialog._refresh_personality()
    assert bars["clingy"].value() == 0.0 and notes["clingy"].text() == "还看不出来"


def test_reset_to_default_is_greyed_out_while_there_is_nothing_to_reset(make):
    dialog, _home, _saved, extras = full_dialog(make)
    extras.traits.update(dict.fromkeys(Extras.AXES, 0.0))
    dialog._refresh_personality()
    assert dialog._personality_reset.isEnabled() is False
    assert _bar_values(dialog) == [0.0, 0.0, 0.0] and _trait_notes(dialog) == ["还看不出来"] * 3
    extras.traits["tsundere"] = 0.25
    dialog._refresh_personality()
    assert dialog._personality_reset.isEnabled()
    assert dialog._trait_notes["tsundere"].text() == "偏傲娇"


def test_resetting_the_personality_asks_first_and_cancel_does_nothing(make, monkeypatch):
    _confirm_boxes(monkeypatch)
    dialog, _home, _saved, extras = full_dialog(make)
    before = _bar_values(dialog)
    FakeMessageBox.pick = "cancel"
    dialog._personality_reset.click()
    (popped,) = FakeMessageBox.made
    assert (popped.title, popped.text) == (
        "调回默认？",
        "它的脾气会回到不偏不倚，之后照旧按你们的相处慢慢变。",
    )
    assert [text for text, _role in popped.added] == ["取消", "调回默认"]
    assert popped.default == "取消" and popped.escape == "取消"
    assert "reset" not in extras.calls and _bar_values(dialog) == before
    assert dialog._personality_reset.isEnabled()


def test_resetting_the_personality_clears_the_bars(make, monkeypatch):
    _confirm_boxes(monkeypatch)
    dialog, home, saved, extras = full_dialog(make)
    FakeMessageBox.pick = "confirm"
    dialog._personality_reset.click()
    assert extras.calls.count("reset") == 1
    assert _bar_values(dialog) == [0.0, 0.0, 0.0]
    assert _trait_notes(dialog) == ["还看不出来"] * 3
    assert dialog._personality_reset.isEnabled() is False
    assert dialog._status.text() == "调回默认了"
    assert saved == [] and not (home / paths.CONFIG_FILE).exists(), "性格不在配置里：不落盘"


def test_a_reset_that_changed_nothing_still_counts_as_done(make, monkeypatch):
    """回调说「之前就没偏」（返回 False），可三根条确实回了中间：也算办成了。"""
    _confirm_boxes(monkeypatch)
    dialog, _home, _saved, extras = full_dialog(make)
    extras.reset_result = False
    FakeMessageBox.pick = "confirm"
    dialog._personality_reset.click()
    assert dialog._status.text() == "调回默认了"


def test_a_reset_that_did_not_work_is_reported(make, monkeypatch):
    """回调说没成、条也确实没动：照实说没调回去，窗口照常。"""
    _confirm_boxes(monkeypatch)
    dialog, _home, _saved, extras = full_dialog(make)
    before = _bar_values(dialog)
    extras.reset_result = extras.reset_works = False
    FakeMessageBox.pick = "confirm"
    dialog._personality_reset.click()
    assert dialog._status.text() == "没能调回去，再试一次。"
    assert _bar_values(dialog) == before and dialog._personality_reset.isEnabled()
    dialog, _home, _saved, _extras = full_dialog(make, reset_personality=_unreadable)
    dialog._personality_reset.click()
    assert dialog._status.text() == "没能调回去，再试一次。"
    assert _bar_values(dialog) == before
    dialog.daily_lines.setChecked(False)  # 窗口还活着，照常能用


def test_the_personality_section_needs_a_way_to_read_it(make, monkeypatch):
    """读的办法没给，「性格」这一节就不出；只给「调回默认」也不出（没什么可看的）。"""
    _confirm_boxes(monkeypatch)  # 真弹了确认框这里就会记下来
    dialog, _home, _saved = make()
    assert not hasattr(dialog, "_personality_section")
    assert "性格" not in _texts(dialog._pages[MEMORY], "sect")
    dialog._refresh_personality()  # 这些都不该炸
    dialog._on_reset_personality()
    dialog, _home, _saved = make(reset_personality=lambda: True)
    assert not hasattr(dialog, "_personality_section")
    dialog, _home, _saved = make(personality=lambda: {"clingy": 0.2})  # 只能看：按钮灰着
    assert not dialog._personality_section.isHidden()
    assert dialog._personality_reset.isEnabled() is False
    dialog._on_reset_personality()  # 没给「调回默认」的办法：连确认框都不弹
    assert FakeMessageBox.made == []
    assert dialog._status.text() == "改动即时生效"


def test_a_personality_that_cannot_be_read_is_reported_not_fatal(make):
    for personality in (_unreadable, lambda: "很黏"):  # 读不出来、读回来的不是一张表
        dialog, _home, _saved, _extras = full_dialog(make, personality=personality)
        assert dialog._personality_unread.text() == "没能读到它的性格。"
        assert not dialog._personality_unread.isHidden() and dialog._personality_section.isHidden()
        assert dialog._personality_reset.isEnabled() is False
    state = {"ok": False}

    def read():
        if not state["ok"]:
            raise OSError("磁盘只读")
        return {"clingy": 0.2, "lively": -0.1, "tsundere": 0.0}

    dialog, _home, _saved, _extras = full_dialog(make, personality=read)
    assert dialog._personality_section.isHidden()
    state["ok"] = True
    dialog.show()  # 下次露面读到了，就好了
    assert not dialog._personality_section.isHidden() and dialog._personality_unread.isHidden()
    assert dialog._personality_reset.isEnabled() and _trait_notes(dialog) == [
        "偏黏人",
        "偏安静",
        "还看不出来",
    ]


def test_the_personality_is_read_again_each_time_the_window_is_shown(make):
    dialog, _home, _saved, extras = full_dialog(make)
    extras.traits["clingy"] = -0.2
    assert dialog._trait_bars["clingy"].value() == pytest.approx(0.8), "还没重新取"
    dialog.show()
    assert dialog._trait_bars["clingy"].value() == pytest.approx(-0.8)
    assert dialog._trait_notes["clingy"].text() == "偏独立"


# ---------------------------------------------------------------- 这些新行跟着界面语言走
def test_the_new_rows_follow_the_ui_language(make, monkeypatch):
    from deskling.core import i18n
    from deskling.ui import settings as settings_module

    monkeypatch.setitem(settings_module.TAKEN_SHORTCUTS, platform.platform_name(), ("Ctrl+Space",))
    dialog, _home, _saved, extras = full_dialog(make)
    _switch_hotkeys_on(dialog)
    _show_every_hotkey_note(dialog)
    dialog.provider.setCurrentIndex(dialog.provider.findData("ollama"))
    extras.chat_count = 0
    dialog._refresh_chat_history()
    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert [dialog.text_size.itemText(i) for i in range(3)] == ["Small", "Medium", "Large"]
        assert "Global shortcuts" in _texts(dialog._pages[HOTKEYS], "sect")
        assert dialog.privacy_btn.text() == "Privacy center"
        assert [
            label.text()
            for label in dialog.privacy_btn.parentWidget().parentWidget().findChildren(QLabel)
        ] == ["Privacy", "What it knows about me, deletable anytime. All on this computer."]
        assert _row_hint(dialog.hotkeys_on).text() == (
            "Once on, other apps can no longer use these key combinations."
        )
        assert "Write it like Ctrl+Alt+Shift+D; leave it blank for no shortcut." in _texts(
            dialog._pages[HOTKEYS], "hint"
        )
        assert [edit.accessibleName() for edit in dialog._hotkey_edits.values()] == [
            "Call it over",
            "Pat it",
            "Chat with it",
            "Mute / unmute",
            "Command palette",
        ]
        assert [edit.placeholderText() for edit in dialog._hotkey_edits.values()] == ["None"] * 5
        assert [dialog._hotkey_notes[a].text() for a in ("come", "pat", "chat")] == [
            "The system or another app often uses this shortcut, so it may not respond.",
            "Can't read this shortcut",
            "This shortcut is already taken",
        ]
        assert [dialog.provider.itemText(i) for i in range(dialog.provider.count())] == [
            "Zhipu",
            "DeepSeek",
            "Moonshot",
            "Qwen",
            "OpenAI",
            "Ollama",
            "LM Studio",
            "Custom",
        ]
        assert (
            dialog._key_hint.text() == "Local models need no key. Chats never leave this computer."
        )
        assert dialog.history_label.text() == "Chat history stays on this computer (0 so far)"
        assert dialog.history_clear.text() == "Clear"
        assert "Personality" in _texts(dialog._pages[MEMORY], "sect")
        assert [label.text() for label, _axis, _pos in dialog._trait_names] == [
            "Clingy",
            "Independent",
            "Lively",
            "Quiet",
            "Tsundere",
            "Direct",
        ]
        assert _trait_notes(dialog) == ["Leaning clingy", "Leaning quiet", "Too early to tell"]
        assert dialog._personality_reset.text() == "Reset to default"
    finally:
        i18n.set_language("zh")
    dialog._retranslate()
    assert [dialog.text_size.itemText(i) for i in range(3)] == ["小", "中", "大"]
    assert dialog.privacy_btn.text() == "隐私中心"
    assert [dialog._hotkey_notes[a].text() for a in ("come", "pat", "chat")] == [
        "系统或别的程序常占着这个组合键，可能按了没反应。",
        "这个组合键的写法认不出来",
        "这个组合键已经被占用了",
    ]
    assert _trait_notes(dialog) == ["偏黏人", "偏安静", "还看不出来"]
    assert dialog.history_label.text() == "对话记录只存在这台电脑上（0 条）"


def test_the_could_not_read_messages_follow_the_ui_language_too(make):
    from deskling.core import i18n

    dialog, _home, _saved, _extras = full_dialog(
        make, personality=_unreadable, chat_history_count=_unreadable
    )
    assert (dialog._personality_unread.text(), dialog.history_label.text()) == (
        "没能读到它的性格。",
        "没能数出对话记录有几条。",
    )
    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert (dialog._personality_unread.text(), dialog.history_label.text()) == (
            "Couldn't read its personality.",
            "Couldn't count the chat history.",
        )
    finally:
        i18n.set_language("zh")


# ---------------------------------------------------------------- 配置清单：每一项都有地方改
def _one(section, key, value):
    """样例表里的一项：往配置里写的那一笔，和程序认下来之后它该是的样子。"""
    return {section: {key: value}}, value


OLLAMA_URL = providers.provider_by_id("ollama").base_url
_QUIET_TIMES = {"behavior": {"quiet_hours_start": "21:00", "quiet_hours_end": "07:15"}}

# 会存进 config.json 的每一个配置项，各配一个和默认值不同的合法样例：键 -> (补丁, 认下来的值)。
# 它是第三份独立的花名册：窗口里的行、core/config.py 的清单、这里，三边要一模一样。
#
# 以后加配置项，三步：在 ui/settings.py 加一行、写上 keys=（这项在别处改的，就往
# CHANGED_ELSEWHERE 里补一行，两个词条中英都写）；到这里补一个样例值；下面的
# SWITCHES / SPINS / FIELDS / 特殊的那几项里挑一处写清楚怎么动它的控件。
SAMPLE = {
    ("ai", "enabled"): _one("ai", "enabled", False),
    (
        "ai",
        "provider",
    ): ({"ai": {"provider": "ollama", "api_base": OLLAMA_URL}}, "ollama"),  # 哪家以地址为准
    ("ai", "api_base"): _one("ai", "api_base", OLLAMA_URL),
    ("ai", "model"): _one("ai", "model", "sample-model"),
    ("ai", "api_key"): _one("ai", "api_key", "sk-sample-key-1234567890"),
    ("ai", "reply_max_chars"): _one("ai", "reply_max_chars", 150),
    ("ai", "timeout_sec"): _one("ai", "timeout_sec", 45),
    ("ai", "max_tokens"): _one("ai", "max_tokens", 512),
    ("ai", "daily_lines_enabled"): _one("ai", "daily_lines_enabled", False),
    ("ai", "daily_lines_count"): _one("ai", "daily_lines_count", 7),
    ("ai", "extra_body"): _one("ai", "extra_body", {"thinking": {"type": "enabled"}}),
    ("behavior", "nap_chance"): _one("behavior", "nap_chance", 0.35),
    ("behavior", "random_call_interval"): _one("behavior", "random_call_interval", 222),
    ("behavior", "hourly_line_budget"): _one("behavior", "hourly_line_budget", 6),
    ("behavior", "line_dedup_enabled"): _one("behavior", "line_dedup_enabled", False),
    ("behavior", "quiet_hours_start"): (_QUIET_TIMES, "21:00"),  # 开关看的是两个时间都有
    ("behavior", "quiet_hours_end"): (_QUIET_TIMES, "07:15"),
    ("behavior", "focus_mode"): _one("behavior", "focus_mode", False),
    ("behavior", "flag_guard"): _one("behavior", "flag_guard", False),
    ("behavior", "return_ritual"): _one("behavior", "return_ritual", False),
    ("behavior", "bedtime_enabled"): _one("behavior", "bedtime_enabled", False),
    ("behavior", "bedtime_weekday"): _one("behavior", "bedtime_weekday", "22:15"),
    ("behavior", "bedtime_weekend"): _one("behavior", "bedtime_weekend", "01:00"),
    ("behavior", "memory_enabled"): _one("behavior", "memory_enabled", False),
    ("behavior", "festivals_enabled"): _one("behavior", "festivals_enabled", False),
    ("behavior", "weekly_report"): _one("behavior", "weekly_report", False),
    ("behavior", "achievements_enabled"): _one("behavior", "achievements_enabled", False),
    ("sleep", "auto_min"): _one("sleep", "auto_min", 15),
    ("sleep", "auto_max"): _one("sleep", "auto_max", 25),
    ("sleep", "idle_sleep_sec"): _one("sleep", "idle_sleep_sec", 42),
    ("health", "sitting"): _one("health", "sitting", True),
    ("health", "water"): _one("health", "water", True),
    ("health", "eyes"): _one("health", "eyes", True),
    ("ui", "language"): _one("ui", "language", "en"),
    ("ui", "text_size"): _one("ui", "text_size", "l"),
    ("ui", "high_contrast"): _one("ui", "high_contrast", True),
    ("hotkeys", "enabled"): _one("hotkeys", "enabled", True),
    ("hotkeys", "come"): _one("hotkeys", "come", "Ctrl+Shift+F1"),
    ("hotkeys", "pat"): _one("hotkeys", "pat", ""),
    ("hotkeys", "chat"): _one("hotkeys", "chat", "Ctrl+Alt+9"),
    ("hotkeys", "mute"): _one("hotkeys", "mute", "Ctrl+Alt+0"),
    ("hotkeys", "palette"): _one("hotkeys", "palette", "Ctrl+Alt+K"),
    ("hotkeys", "ignore_fullscreen"): _one("hotkeys", "ignore_fullscreen", False),
    ("update", "auto_check"): _one("update", "auto_check", True),
    ("packs", "enabled"): _one("packs", "enabled", ["sample_pack"]),
    ("plugins", "enabled"): _one("plugins", "enabled", ["sample"]),
    ("plugins", "settings"): _one("plugins", "settings", {"sample": {"city": "北京", "unit": "f"}}),
    ("sound", "volume"): _one("sound", "volume", 0.37),
    ("sound", "voice"): _one("sound", "voice", True),
    ("pomodoro", "work_min"): _one("pomodoro", "work_min", 45),
    ("pomodoro", "break_min"): _one("pomodoro", "break_min", 15),
    # 小窝的四项在桌宠右键菜单里改，设置窗口里没有控件；读配置时原样认下
    ("home", "enabled"): _one("home", "enabled", True),
    ("home", "hidden"): _one("home", "hidden", True),
    ("home", "screen"): _one("home", "screen", "外接的那块"),
    ("home", "corner"): _one("home", "corner", "left"),
    ("sync", "enabled"): _one("sync", "enabled", True),
    ("sync", "folder"): _one("sync", "folder", "/sample-drive"),
}

# 每一项在窗口里怎么动：开关、数字框、单行文本框按名字找控件，其余的各有各的做法
SWITCHES = {
    ("ui", "high_contrast"): "high_contrast",
    ("update", "auto_check"): "update_auto",
    ("sound", "voice"): "voice_say",
    ("behavior", "bedtime_enabled"): "bedtime",
    ("behavior", "focus_mode"): "focus_mode",
    ("behavior", "flag_guard"): "flag_guard",
    ("behavior", "return_ritual"): "return_ritual",
    ("behavior", "memory_enabled"): "memory",
    ("behavior", "festivals_enabled"): "festivals",
    ("behavior", "line_dedup_enabled"): "line_dedup",
    ("behavior", "weekly_report"): "weekly_report",
    ("behavior", "achievements_enabled"): "achievements",
    ("health", "sitting"): "health_sitting",
    ("health", "water"): "health_water",
    ("health", "eyes"): "health_eyes",
    ("ai", "enabled"): "ai_enabled",
    ("ai", "daily_lines_enabled"): "daily_lines",
    ("hotkeys", "enabled"): "hotkeys_on",
    ("hotkeys", "ignore_fullscreen"): "hotkeys_fullscreen",
}
SPINS = {
    ("sleep", "auto_min"): "nap_min",
    ("sleep", "auto_max"): "nap_max",
    ("sleep", "idle_sleep_sec"): "idle_sleep",
    ("behavior", "nap_chance"): "nap_chance",  # 框里是百分数
    ("behavior", "random_call_interval"): "call_interval",
    ("behavior", "hourly_line_budget"): "hourly_budget",
    ("pomodoro", "work_min"): "pomodoro_work",
    ("pomodoro", "break_min"): "pomodoro_break",
    ("ai", "reply_max_chars"): "reply_max_chars",
    ("ai", "timeout_sec"): "timeout",
    ("ai", "daily_lines_count"): "daily_count",
}
FIELDS = {("ai", "api_base"): "api_base", ("ai", "model"): "model"}


def _same(value, want):
    """元组和列表算一回事：配置对象里是元组，文件里是列表。"""
    return (list(value) if isinstance(value, (list, tuple)) else value) == want


def _keys_on_page(dialog, page):
    """这一页里的行管着的配置项。"""
    return sorted(
        {
            key
            for row, keys in dialog._key_rows
            for key in keys
            if dialog._pages[page].isAncestorOf(row)
        }
    )


def _with_pack(tmp_path, pack_id="sample_pack", name="样例包"):
    """主目录里放进一个能用的资源包，「资源包」页才有开关可拨。"""
    root = tmp_path / "home" / "packs" / pack_id
    root.mkdir(parents=True)
    (root / "pack.json").write_text(json.dumps({"id": pack_id, "name": name}), encoding="utf-8")


def _answer(field, value):
    """往它问你的一样东西里填上答案：挑一个的就选，一行字就打字回车。"""
    if field._setting.kind == CHOICE:
        field._combo.setCurrentIndex(field._combo.findData(value))
    else:
        field._edit.setText(value)
        field._edit.editingFinished.emit()


def _change(dialog, key, want, qtbot):
    """像主人一样动这一项的控件：开关就拨、数字框就填、文本框就打字。"""
    section, name = key
    if key in SWITCHES:
        getattr(dialog, SWITCHES[key]).setChecked(want)
    elif key in SPINS:
        getattr(dialog, SPINS[key]).setValue(round(want * 100) if name == "nap_chance" else want)
    elif key in FIELDS:
        field = getattr(dialog, FIELDS[key])
        field.setText(want)
        field.editingFinished.emit()  # 文本框在失焦/回车时才算数
    elif key == ("ui", "language"):
        dialog.language.setCurrentIndex(dialog.language.findData(want))
    elif key == ("ui", "text_size"):
        dialog.text_size.setCurrentIndex(dialog.text_size.findData(want))
    elif key == ("sound", "volume"):
        dialog.volume.setValue(round(want * 100))
    elif key == ("ai", "provider"):
        dialog.provider.setCurrentIndex(dialog.provider.findData(want))
    elif key == ("ai", "api_key"):
        dialog.api_key.clear()
        qtbot.keyClicks(dialog.api_key, want)  # 程序 setText 不算主人改的，得真的敲进去
        dialog.api_key.editingFinished.emit()  # 敲完回车或者点到别处才算改完
    elif key == ("ai", "max_tokens"):
        dialog.max_tokens_auto.setChecked(False)  # 关掉「自动」才用框里的数
        assert dialog.max_tokens.isEnabled(), "关掉「自动」，数字框得亮着才填得进去"
        dialog.max_tokens.setValue(want)
    elif key == ("ai", "extra_body"):
        dialog.extra_body.setText(json.dumps(want))
        dialog.extra_body.editingFinished.emit()
    elif key == ("sync", "enabled"):
        dialog.sync_switch.setChecked(want)
    elif key == ("sync", "folder"):  # 文件夹在对话框里挑；测试里直接放进「选好的」那一格
        dialog._sync_folder = want
        dialog._show_sync_folder()
        dialog._queue_save()  # 真实路径里 _pick_sync_folder 会排一次保存
    elif key == ("packs", "enabled"):
        for pack_id in want:
            dialog._pack_switches[pack_id].setChecked(True)
    elif key == ("plugins", "enabled"):
        for plugin_id in want:
            dialog._plugin_switches[plugin_id].setChecked(True)
    elif key == ("plugins", "settings"):
        for (plugin_id, name), field in dialog._plugin_fields.items():
            _answer(field, want[plugin_id][name])
    elif section == "hotkeys":
        dialog.hotkeys_on.setChecked(True)  # 开关开着，三行组合键才算改完了
        if name != "enabled":
            dialog._hotkey_edits[name].setText(want)
            dialog._hotkey_edits[name].editingFinished.emit()
    elif name.startswith("quiet_hours"):
        dialog.quiet.setChecked(True)  # 开关关着时两个时间存成空串
        edit = dialog.quiet_start if name == "quiet_hours_start" else dialog.quiet_end
        hour, minute = map(int, want.split(":"))
        edit.setTime(QTime(hour, minute))
    else:  # bedtime_weekday / bedtime_weekend：控件名就是键名
        hour, minute = map(int, want.split(":"))
        getattr(dialog, name).setTime(QTime(hour, minute))


def test_the_sample_list_is_the_whole_config():
    """样例表就是全部配置项：配置类里每个段的每个字段都在表里，和 core/config.py 的清单也一样。
    往配置类加了字段却忘了登记，先在这里拦住。"""
    from deskling.ui import settings as settings_module

    sections = typing.get_type_hints(AppConfig)
    fields = {
        (section, field.name)
        for section, cls in sections.items()
        if dataclasses.is_dataclass(cls)
        for field in dataclasses.fields(cls)
    }
    assert {name for name, cls in sections.items() if not dataclasses.is_dataclass(cls)} == {
        "source",
        "warnings",
    }, "AppConfig 里多了一个不是配置段的字段：想想它要不要落盘、要不要进设置窗口"
    assert fields == set(persisted_keys()), sorted(fields ^ set(persisted_keys()))
    assert fields == set(SAMPLE), sorted(fields ^ set(SAMPLE))
    # 「怎么动它的控件」也一项不缺：新加一项时逼着人在这里写清楚
    special = {
        ("ui", "language"),
        ("ui", "text_size"),
        ("sound", "volume"),
        ("ai", "provider"),
        ("ai", "api_key"),
        ("ai", "max_tokens"),
        ("ai", "extra_body"),
        ("packs", "enabled"),
        ("plugins", "enabled"),
        ("plugins", "settings"),
        ("behavior", "quiet_hours_start"),
        ("behavior", "quiet_hours_end"),
        ("behavior", "bedtime_weekday"),
        ("behavior", "bedtime_weekend"),
        # 同步的开关是开关，文件夹靠对话框挑（见 ui/settings.py 的 _pick_sync_folder）
        ("sync", "enabled"),
        ("sync", "folder"),
    }
    assert (
        set(SWITCHES)
        | set(SPINS)
        | set(FIELDS)
        | special
        | {("hotkeys", name) for name in ("enabled", "come", "pat", "chat", "mute", "palette")}
        # 在别处改的那几项窗口里没有控件，但一样在表里
        | {key for key, _where, _hint in settings_module.CHANGED_ELSEWHERE}
        == fields
    )


@pytest.mark.parametrize("key", sorted(SAMPLE))
def test_each_sample_is_a_value_the_loader_keeps(key):
    """样例值都是读配置时原样认下的合法值：不然对账对上了也说明不了什么。"""
    patch, want = SAMPLE[key]
    section, name = key
    value = getattr(getattr(config_from_dict(patch, env={}), section), name)
    assert _same(value, want)


def test_no_config_item_can_only_be_changed_by_hand(make):
    """没有哪一项配置只能手改 JSON：窗口里的行管的键，加上「在别处改」的清单，
    正好是会落盘的全部配置项。"""
    from deskling.ui import settings as settings_module

    dialog, _home, _saved, _extras = full_dialog(make)
    in_rows = [key for _row, keys in dialog._key_rows for key in keys]
    elsewhere = [key for key, _where, _hint in settings_module.CHANGED_ELSEWHERE]
    assert sorted(set(in_rows + elsewhere) - set(persisted_keys())) == [], (
        "设置窗口登记了一个配置里没有的键（拼错了？）"
    )
    missing = sorted(set(persisted_keys()) - set(in_rows) - set(elsewhere))
    assert missing == [], f"这些配置项在窗口里没有控件，也没列进「在别处改」: {missing}"
    for row, keys in dialog._key_rows:  # 登记过的行都真的长在窗口里
        assert dialog.isAncestorOf(row), keys
    for key, where, hint in settings_module.CHANGED_ELSEWHERE:
        assert key not in in_rows, f"{key} 既在窗口里又在别处改，两头会打架"
        assert i18n.translated(where, "zh") != where and i18n.translated(hint, "en") != hint
    # 「在别处改」的清单不空，高级页就出这一节：小窝的四项在同一个地方改，并成一行
    page = dialog._pages[ADVANCED]
    assert "在别处改的设置" in _texts(page, "sect")
    words = " ".join(label.text() for label in page.findChildren(QLabel))
    assert all(f"home.{name}" in words for name in ("enabled", "hidden", "screen", "corner"))
    assert i18n.tr("set_elsewhere_home_why") in _texts(page, "hint")
    assert sum(1 for text in _texts(page, "hint") if text == i18n.tr("set_elsewhere_home_why")) == 1


def test_when_nothing_is_changed_somewhere_else_the_advanced_page_skips_that_section(
    make, monkeypatch
):
    """清单是空的时，高级页不出「在别处改」这一节，也不留空地方。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module, "CHANGED_ELSEWHERE", ())
    dialog, _home, _saved, _extras = full_dialog(make)
    assert "在别处改的设置" not in _texts(dialog._pages[ADVANCED], "sect")


def test_settings_changed_somewhere_else_are_listed_on_the_advanced_page(make, monkeypatch):
    """在别处改的设置（别的入口的开关这些）在高级页列出来：去哪儿改、一句说明、它的键名。
    这里换一张两行的表看它长出来的样子。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(
        settings_module,
        "CHANGED_ELSEWHERE",
        (
            (("behavior", "quiet_hours_start"), "tray_focus", "set_quiet_hint"),
            (("packs", "enabled"), "packs_open_dir", "packs_hint"),
        ),
    )
    dialog, _home, _saved, _extras = full_dialog(make)
    page = dialog._pages[ADVANCED]
    assert _texts(page, "sect")[-1] == "在别处改的设置"
    notes = [label.text() for label in page.findChildren(QLabel, "hint")]
    assert "behavior.quiet_hours_start" in notes and "packs.enabled" in notes
    words = [label.text() for label in page.findChildren(QLabel) if label.objectName() != "hint"]
    assert i18n.tr("tray_focus") in words and i18n.tr("packs_open_dir") in words
    assert i18n.tr("set_quiet_hint") in notes and i18n.tr("packs_hint") in notes
    # 搜键名也找得到这两行（免打扰那项在专注页本来就有行，这里只看高级页的）
    dialog._search.setText("quiet_hours_start")
    listed = [unit for home_page, unit, _at in dialog._moved if home_page is page]
    assert len(listed) == 1 and "behavior.quiet_hours_start" in [
        label.text() for label in listed[0].findChildren(QLabel)
    ]
    dialog._search.clear()
    assert dialog._moved == []


PAGE_NAMES = ["常规", "作息", "专注", "陪伴", "记忆", "AI", "资源包", "集成", "快捷键", "高级"]


@pytest.mark.parametrize("page", range(10), ids=PAGE_NAMES)
def test_every_item_on_a_page_can_be_changed_from_the_window(
    make, tmp_path, qtbot, clean_env, page
):
    """每一项配置挨个从窗口里改一遍：界面上动一下，values() 跟着变，落盘的是它，
    应用层收到的也是它。每一页从默认配置出发、真的动控件——拿配置建窗口再读 values()
    看不出接没接上（values 本来就以打开时的配置为底）。"""
    _with_pack(tmp_path)
    dialog, home, saved = make(muted=False, hotkeys_supported=lambda: True)
    keys = _keys_on_page(dialog, page)
    assert keys, "这一页没有登记任何配置项"
    for key in keys:
        want = SAMPLE[key][1]
        section, name = key
        _change(dialog, key, want, qtbot)
        assert dialog._flush_save(), f"{key}: 没落盘"
        assert _same(getattr(getattr(dialog.values(), section), name), want), f"{key}: values()"
        assert _same(read(home)[section][name], want), f"{key}: 落盘的"
        assert _same(getattr(getattr(saved[-1][0], section), name), want), f"{key}: 应用层收到的"
    assert saved, "一次都没保存"


def test_search_can_find_every_setting_by_its_config_key(make):
    """搜配置里的键名（timeout_sec）也找得到它那一行：登记过的每一行都在搜索的花名册上。"""
    dialog, _home, _saved, _extras = full_dialog(make)
    index = dialog._search_index()
    for row, keys in dialog._key_rows:
        units = [unit for _page, unit, _texts in index if unit is row or unit.isAncestorOf(row)]
        assert len(units) == 1, keys
        texts = next(texts for _page, unit, texts in index if unit is units[0])
        for section, key in keys:
            assert f"{section}.{key}" in texts


# ---------------------------------------------------------------- 集成页
def _labels(widget):
    """``widget`` 里所有标签上的字（空串也算，顺序是界面上从上到下的顺序）。"""
    return [label.text() for label in widget.findChildren(QLabel)]


def _block_of(dialog, plugin_id):
    """一条集成的那一块：它问的每一样都长在这一块里。搜索搬走的就是它。"""
    setting = dialog._plugin_classes[plugin_id].settings[0]
    field = dialog._plugin_fields[(plugin_id, setting.key)]
    return next(unit for _page, unit, _texts in dialog._search_index() if unit.isAncestorOf(field))


def test_the_integrations_page_shows_what_came_with_the_program_and_what_it_asks(make):
    """随程序带来的每条集成一块：名字、一句话、它能碰你什么、开关；下面是它问你的那几样，
    你上回答过的摆在格子里，没答过的就是它声明的默认值。"""
    config = config_from_dict(
        {"plugins": {"enabled": ["sample"], "settings": {"sample": {"city": "北京"}}}}, env={}
    )
    dialog, _home, _saved = make(config=config)
    page = dialog._pages[PLUGINS]
    assert [label.text() for label in page.findChildren(QLabel, "hint")][:1] == [
        i18n.tr("plugins_what")
    ]
    head = dialog._plugin_touch["sample"].parentWidget()
    assert _labels(head) == [
        "样例",
        "拿一座城市做例子。",
        i18n.tr("plug_perm_files"),
        "",  # 关着的（或者没什么可说的）不出「现在怎么样」
    ]
    switch = dialog._plugin_switches["sample"]
    assert head.isAncestorOf(switch) and switch.isChecked() is True
    fields = dialog._plugin_fields
    assert set(fields) == {("sample", "city"), ("sample", "unit")}
    assert (fields[("sample", "city")].value(), fields[("sample", "unit")].value()) == ("北京", "c")
    words = _labels(page)
    assert "城市" in words and "怎么写温度" in words and "摄氏还是华氏。" in words
    combo = fields[("sample", "unit")]._combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["摄氏", "华氏"]
    assert [combo.itemData(i) for i in range(combo.count())] == ["c", "f"]
    assert i18n.tr("plug_perm_location") not in words  # 它没要的权限不写


def test_without_a_host_the_integrations_page_is_just_an_explanation(make):
    """没给宿主（或者这个版本一条集成都没带）：一页只有说明，那两项配置由说明行代管，
    对账和搜索才找得到它们。"""
    dialog, _home, _saved = make(integrations=None)
    page = dialog._pages[PLUGINS]
    assert (dialog._plugin_switches, dialog._plugin_fields) == ({}, {})
    assert [label.text() for label in page.findChildren(QLabel, "hint")] == [
        i18n.tr("plugins_what"),
        i18n.tr("plugins_empty"),
    ]
    assert _keys_on_page(dialog, PLUGINS) == [("plugins", "enabled"), ("plugins", "settings")]


def test_a_host_with_nothing_in_it_looks_the_same_as_no_host(make):
    dialog, _home, _saved = make(integrations=PluginHost([]))
    assert i18n.tr("plugins_empty") in _labels(dialog._pages[PLUGINS])


def test_switching_an_integration_on_and_answering_it_are_saved_and_applied(make):
    """开关和你答的都照别的设置一样：改了就落盘、应用层收到的也是它。"""
    dialog, home, saved = make()
    dialog._plugin_switches["sample"].setChecked(True)
    assert _settled(dialog)
    assert read(home)["plugins"] == {"enabled": ["sample"], "settings": {}}
    assert saved[-1][0].plugins.enabled == ("sample",)
    _answer(dialog._plugin_fields[("sample", "city")], "北京")
    assert _settled(dialog)
    assert read(home)["plugins"]["settings"] == {"sample": {"city": "北京", "unit": "c"}}
    assert saved[-1][0].plugins.settings == {"sample": {"city": "北京", "unit": "c"}}
    _answer(dialog._plugin_fields[("sample", "unit")], "f")
    assert _settled(dialog)
    assert read(home)["plugins"]["settings"] == {"sample": {"city": "北京", "unit": "f"}}
    dialog._plugin_switches["sample"].setChecked(False)  # 关掉只动开关：答过的留着
    assert _settled(dialog)
    assert read(home)["plugins"] == {
        "enabled": [],
        "settings": {"sample": {"city": "北京", "unit": "f"}},
    }


def test_typing_half_an_answer_is_not_answering_yet(make):
    """一行字要回车或者点到别处才算改完；点走了可什么都没改，也不算。"""
    dialog, home, _saved = make()
    field = dialog._plugin_fields[("sample", "city")]
    field._edit.setText("北")
    assert not dialog._save_timer.isActive() and dialog._plugin_touched == set()
    field._edit.setText("")
    field._edit.editingFinished.emit()
    assert not dialog._save_timer.isActive() and not (home / paths.CONFIG_FILE).exists()


def test_only_the_integration_you_touched_is_replaced_as_a_whole(make):
    """你动过它问的东西的那条集成，这一段整个换掉：去掉的一行、配置里早就不要的旧键都不留。
    没动过的（连名单里已经没有的）原样留着。"""
    config = config_from_dict(
        {
            "plugins": {
                "enabled": ["sample"],
                "settings": {
                    "sample": {"city": "旧城", "unit": "f", "old_key": 1},
                    "retired": {"city": "别的城市"},
                },
            }
        },
        env={},
    )
    dialog, home, _saved = make(config=config)
    assert dialog._plugin_fields[("sample", "city")].value() == "旧城"
    kept = {
        "sample": {"city": "旧城", "unit": "f", "old_key": 1},
        "retired": {"city": "别的城市"},
    }
    dialog.nap_max.setValue(45)  # 改的是别的设置：集成那几样一个字不动
    assert _settled(dialog)
    assert read(home)["plugins"]["settings"] == kept
    _answer(dialog._plugin_fields[("sample", "unit")], "c")
    assert _settled(dialog)
    assert read(home)["plugins"]["settings"] == {
        "sample": {"city": "旧城", "unit": "c"},
        "retired": {"city": "别的城市"},
    }


def test_saving_a_setting_leaves_what_the_home_menu_just_changed_alone(make):
    """小窝的几项在右键菜单里改。窗口开着的时候从那儿把小窝打开，再在窗口里改别的并存盘：
    文件里小窝还开着——窗口不管的几项，存的时候一个字不碰。"""
    dialog, home, _saved = make()
    dialog.nap_max.setValue(45)
    assert _settled(dialog)
    data = read(home)
    assert "home" not in data  # 窗口没开过小窝，也不会替它凭空写出一段
    data["home"] = {"enabled": True, "corner": "left", "screen": "副屏"}  # 右键菜单存的
    (home / paths.CONFIG_FILE).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    dialog.call_interval.setValue(300)
    assert _settled(dialog)
    assert read(home)["home"] == {"enabled": True, "corner": "left", "screen": "副屏"}


def test_the_page_says_how_each_integration_is_doing(make, qtbot):
    """开着的那条写上「现在怎么样」，出错了标红；关着的不写。存了设置之后宿主才把它重起，
    所以隔一会儿自己再看一眼。"""
    host = _Host(Sample, sample=Status(FAILED))
    dialog, _home, _saved = make(
        config=config_from_dict({"plugins": {"enabled": ["sample"]}}, env={}), integrations=host
    )
    state = dialog._plugin_state["sample"]
    assert state.text() == i18n.tr("plug_state_failed") and not state.isHidden()
    assert NOTE_ERROR_CSS in state.styleSheet()
    host.statuses["sample"] = Status(SETUP)
    dialog.refresh_integrations()
    assert state.text() == i18n.tr("plug_state_setup") and NOTE_ERROR_CSS not in state.styleSheet()
    host.statuses["sample"] = Status(OFF)
    dialog.refresh_integrations()
    assert state.isHidden()

    # 存设置：宿主这会儿才刚把它重起，先说「正在起来」，过一会儿换成它真的怎么样了
    host.statuses["sample"] = Status(STARTING)
    _answer(dialog._plugin_fields[("sample", "city")], "北京")
    assert _settled(dialog)
    assert state.text() == i18n.tr("plug_state_starting")
    host.statuses["sample"] = Status(ACTIVE)  # 宿主那边起来了
    qtbot.waitUntil(lambda: state.text() == i18n.tr("plug_state_active"), timeout=4000)


def test_a_window_gone_before_it_looks_again_is_left_alone(tmp_path, qtbot, capsys):
    """存完设置排了一次「过会儿再看一眼它怎么样」；窗口在那之前就销毁了，
    那一眼不能再碰里面的控件。"""
    host = _Host(Sample, sample=Status(STARTING))
    config = config_from_dict({"plugins": {"enabled": ["sample"]}}, env={})
    dialog = SettingsDialog(  # 不交给 qtbot：这个窗口在这儿就销毁
        config, home=tmp_path, muted=False, on_save=lambda cfg, is_muted: None, integrations=host
    )
    _answer(dialog._plugin_fields[("sample", "city")], "北京")
    assert _settled(dialog)
    dialog.deleteLater()
    qtbot.wait(2000)  # 窗口销毁了，排着的那一眼也到点了
    with pytest.raises(RuntimeError):
        dialog.close()  # 它的确没了
    assert "RuntimeError" not in capsys.readouterr().err


def test_a_file_is_chosen_in_a_dialog_and_several_lines_are_one_per_row(make, monkeypatch):
    """一个文件：旁边的「选…」打开文件对话框，选了才算改了，取消不算。好几行：一行一条，
    末尾永远留着一行空的，往里打字就多出一条，✕ 去掉一条。"""
    chosen = [("", ""), ("/tmp/demo/todo.md", "All files (*)")]  # 第一回点了取消
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *args, **kw: chosen.pop(0))
    )
    config = config_from_dict({"plugins": {"settings": {"demo": {"repos": ["a", "b"]}}}}, env={})
    dialog, home, _saved = make(config=config, integrations=_Host(Sample, Demo))
    lines = dialog._plugin_fields[("demo", "repos")]
    box = lines._lines
    assert (lines.value(), len(box._edits)) == (["a", "b"], 3)  # 末尾那一行是空的
    box._edits[-1].setText("c")
    assert len(box._edits) == 4 and dialog._plugin_touched == set()  # 多出一行，可还没改完
    box._removes[0].click()  # 去掉第一行：算改完了
    assert (lines.value(), dialog._plugin_touched) == (["b", "c"], {"demo"})
    assert _settled(dialog)
    assert read(home)["plugins"]["settings"] == {"demo": {"todo": "", "repos": ["b", "c"]}}
    assert len(box._edits) == len(box._removes) == 3  # 去掉了一行，末尾那一行空的还在
    box._edits[-1].setText("  ")  # 只有空格：不算一条，也不多出一行
    box._removes[-1].click()  # 末尾那一行去不掉：只把字清掉
    assert (len(box._edits), box._edits[-1].text(), lines.value()) == (3, "", ["b", "c"])

    pick = dialog._plugin_fields[("demo", "todo")]
    pick._pick.click()  # 取消：什么都不变
    assert pick.value() == "" and len(dialog._plugin_touched) == 1
    pick._pick.click()
    assert pick.value() == "/tmp/demo/todo.md"
    assert _settled(dialog)
    assert read(home)["plugins"]["settings"]["demo"]["todo"] == "/tmp/demo/todo.md"


def test_a_folder_is_chosen_the_same_way_as_a_file(make, monkeypatch):
    """要的是一个文件夹（一个仓库）：「选…」打开的是选文件夹的对话框，不是选文件的。
    选了才算改了，取消不算。"""

    class Repos(Sample):
        id = "repos"
        permissions = (PERM_FILES,)
        settings = (Setting("repo", PATH, pick=PICK_FOLDER),)

    calls = []

    def choose(parent, title, start):
        calls.append((title, start))
        return "/tmp/repo"

    monkeypatch.setattr(
        QFileDialog,
        "getExistingDirectory",
        staticmethod(lambda parent, title, start: choose(parent, title, start)),
    )
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        staticmethod(lambda *args, **kw: (_ for _ in ()).throw(AssertionError("要的是文件夹"))),
    )
    dialog, home, _saved = make(integrations=_Host(Sample, Repos))
    field = dialog._plugin_fields[("repos", "repo")]
    assert i18n.tr("plugins_pick_folder") != "plugins_pick_folder"  # 这句话两种语言都写了
    field._pick.click()
    assert field.value() == "/tmp/repo" and dialog._plugin_touched == {"repos"}
    assert calls == [(i18n.tr("plugins_pick_folder"), "")]
    field._pick.click()  # 第二回从已经选的那个文件夹看起
    assert calls[-1] == (i18n.tr("plugins_pick_folder"), "/tmp/repo")
    assert _settled(dialog)
    assert read(home)["plugins"]["settings"]["repos"] == {"repo": "/tmp/repo"}


def test_the_integrations_page_follows_the_ui_language(make):
    from deskling.ui.integrations import permissions_line

    host = _Host(Sample, Demo, sample=Status(FAILED))
    dialog, _home, _saved = make(
        config=config_from_dict({"plugins": {"enabled": ["sample"]}}, env={}), integrations=host
    )
    assert permissions_line(Demo) == "读你指定的文件 · 知道你的大致位置"
    assert dialog._plugin_touch["demo"].text() == "读你指定的文件 · 知道你的大致位置"
    assert dialog._plugin_state["sample"].text() == "它自己出错了，这次运行里不再起来"
    assert dialog._plugin_fields[("sample", "unit")]._combo.itemText(1) == "华氏"
    assert dialog._plugin_fields[("demo", "todo")]._pick.text() == "选…"
    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert dialog._nav_buttons[PLUGINS].text() == "Integrations"
        assert dialog._plugin_touch["sample"].text() == i18n.tr("plug_perm_files")
        assert " · " in dialog._plugin_touch["demo"].text()
        assert dialog._plugin_state["sample"].text() == i18n.tr("plug_state_failed")
        assert dialog._plugin_fields[("sample", "unit")]._combo.itemText(1) == "Fahrenheit"
        assert dialog._plugin_fields[("demo", "todo")]._pick.text() == "Choose…"
        assert i18n.tr("plugins_empty") != "plugins_empty"
    finally:
        i18n.set_language("zh")


def test_an_integration_that_is_switched_off_says_nothing_however_the_host_feels(make):
    """开关关着的不写「现在怎么样」，不管宿主那边还说什么（刚关掉的那一会儿它还没收工）。"""
    host = _Host(Sample, sample=Status(ACTIVE))
    dialog, _home, _saved = make(integrations=host)
    state = dialog._plugin_state["sample"]
    assert state.isHidden()
    switch = dialog._plugin_switches["sample"]
    switch.blockSignals(True)  # 只看它说的话，不排保存
    switch.setChecked(True)
    switch.blockSignals(False)
    dialog.refresh_integrations()
    assert not state.isHidden() and state.text() == i18n.tr("plug_state_active")
    switch.blockSignals(True)
    switch.setChecked(False)
    switch.blockSignals(False)
    dialog.refresh_integrations()
    assert state.isHidden()


def test_search_finds_an_integration_by_its_name_its_key_or_what_it_asks(make):
    """搜它的名字、搜配置里的键名、搜它问你的那样东西，都能把那一块搬到结果里；清空就回去。"""
    dialog, _home, _saved = make()
    page = dialog._pages[PLUGINS]
    block = _block_of(dialog, "sample")

    def moved():
        return [unit for home_page, unit, _at in dialog._moved if home_page is page]

    dialog._search.setText("样例")
    assert moved() == [block]
    dialog._search.setText("plugins.settings")
    note = next(  # 说明行代管着这一项
        row
        for row, keys in dialog._key_rows
        if ("plugins", "settings") in keys and row is not block and not block.isAncestorOf(row)
    )
    assert set(map(id, moved())) == {id(note), id(block)}
    dialog._search.setText("城市")
    assert moved() == [block]
    dialog._search.clear()
    assert dialog._moved == [] and page.isAncestorOf(block)


@pytest.mark.parametrize("size", ["s", "m", "l"])
def test_a_page_full_of_integrations_renders_and_scrolls_to_its_last_row(make, monkeypatch, size):
    """一页排满集成：三档字号下都画得出来、窗口不超出屏幕；放不下的在页里滚，
    滚到底最后一样东西整个看得见。"""
    from deskling.ui import settings as settings_module

    classes = tuple(type(f"Plug{n}", (Demo,), {"id": f"plug{n}"}) for n in range(6))
    for cls in classes:  # 每一条自己的话
        monkeypatch.setitem(i18n._catalogs["zh"], f"plug_name_{cls.id}", cls.id)
        monkeypatch.setitem(i18n._catalogs["zh"], f"plug_what_{cls.id}", "问一个文件和好几行。")
        for setting in cls.settings:
            monkeypatch.setitem(i18n._catalogs["zh"], f"plug_set_{cls.id}_{setting.key}", "待办")
            monkeypatch.setitem(
                i18n._catalogs["zh"], f"plug_set_{cls.id}_{setting.key}_why", "一样东西。"
            )
    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    monkeypatch.setattr(SettingsDialog, "_screen_cap", lambda self: 420)
    fonts.set_text_size(size)
    dialog, _home, _saved = make(integrations=_Host(*classes))
    dialog._content.setCurrentIndex(PLUGINS)
    dialog.show()
    _settle_layout()
    assert not dialog.grab().isNull() and dialog.height() <= dialog._screen_cap()
    scroll = dialog._content.widget(PLUGINS)
    assert scroll.verticalScrollBar().maximum() > 0, "六条集成在这一档字号下放不下才测得到滚"
    bottom = _bottom_row(dialog._pages[PLUGINS])
    assert not _fully_shown(bottom)
    scroll.ensureWidgetVisible(bottom)
    _settle_layout()
    assert _fully_shown(bottom)
    last = dialog._plugin_fields[("plug5", "repos")]  # 它问的最后一样
    scroll.ensureWidgetVisible(last)
    _settle_layout()
    assert _fully_shown(last)


def test_on_a_laptop_screen_two_integrations_fit_at_the_default_size(make, monkeypatch):
    """13 寸那种屏幕、默认字号：带两条集成的集成页不用滚，一屏看得见。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    monkeypatch.setattr(SettingsDialog, "_screen_cap", lambda self: 704)
    dialog, _home, _saved = make(integrations=_Host(Sample, Demo))
    dialog.show()
    dialog._content.setCurrentIndex(PLUGINS)
    _settle_layout()
    assert dialog._content.widget(PLUGINS).verticalScrollBar().maximum() == 0
    # 它问的那几行和别的页对齐：单行框的右缘挨着「选…」按钮，不撑破内容区
    page = dialog._pages[PLUGINS]
    field = dialog._plugin_fields[("demo", "todo")]
    assert field._edit.width() == FIELD_WIDTH - BUTTON_WIDTH - 6
    assert field.mapTo(page, QPoint(field.width(), 0)).x() <= page.width()


# ---------------------------------------------------------------- AI 页：总开关
def test_the_ai_master_switch_greys_out_the_model_rows_and_is_saved(make, clean_env):
    """总开关关了：模型、Key 这些行整行淡下去，落盘，应用层收到的也是「关」。"""
    dialog, home, saved = make(muted=False)
    assert dialog.ai_enabled.isChecked()
    assert dialog.provider.isEnabled() and dialog.api_key.isEnabled()
    dialog.ai_enabled.setChecked(False)
    assert _settled(dialog)
    assert read(home)["ai"]["enabled"] is False
    assert saved[0][0].ai.enabled is False and saved[0][0].ai.configured is False
    for row in dialog._ai_rows:
        assert row.isEnabled() is False
    assert dialog.test_btn.isEnabled(), "「测试连接」是主人亲手点的一下，不跟着淡"
    dialog.ai_enabled.setChecked(True)
    assert _settled(dialog)
    assert dialog.provider.isEnabled() and read(home)["ai"]["enabled"] is True


def test_a_window_opened_with_ai_off_starts_greyed(make):
    config = config_from_dict({"ai": {"api_key": KEY, "model": "m0", "enabled": False}}, env={})
    dialog, _home, _saved = make(config=config, muted=False)
    assert dialog.ai_enabled.isChecked() is False
    assert not dialog.api_key.isEnabled() and dialog.test_btn.isEnabled()


def test_connection_can_still_be_tested_while_the_master_switch_is_off(
    make, qtbot, monkeypatch, clean_env
):
    """总开关关着也能「测试连接」：那是主人亲手点的一下，只看 Key 像不像真的。"""
    opener, requests = _offline(lambda request: _says("喵"))
    _test_with(monkeypatch, opener)
    config = config_from_dict({"ai": {"api_key": KEY, "model": "m0", "enabled": False}}, env={})
    dialog, _home, _saved = make(config=config, muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert len(requests) == 1 and "API Key" not in dialog.ping_status.text()


# ---------------------------------------------------------------- 高级页：对话的高级选项
def test_how_long_to_wait_shows_what_is_saved_and_saves_what_is_typed(make, clean_env):
    config = config_from_dict({"ai": {"api_key": KEY, "model": "m0", "timeout_sec": 77}}, env={})
    dialog, home, saved = make(config=config, muted=False)
    assert dialog.timeout.value() == 77
    assert (dialog.timeout.minimum(), dialog.timeout.maximum()) == (3, 120), (
        "范围和读配置时认的一样"
    )
    dialog.timeout.setValue(45)
    assert dialog._flush_save()
    assert read(home)["ai"]["timeout_sec"] == 45.0 and saved[0][0].ai.timeout_sec == 45.0


def test_the_reply_budget_is_automatic_until_the_switch_goes_off(make, clean_env):
    """「自动」开着：数字框灰着，文件里 max_tokens 是 null（读配置时不写和 null 是一个意思）。
    关了才用框里的数。"""
    dialog, home, saved = make(muted=False)
    assert dialog.max_tokens_auto.isChecked() and dialog.max_tokens.isEnabled() is False
    assert (dialog.max_tokens.minimum(), dialog.max_tokens.maximum()) == (64, 8192)
    dialog.timeout.setValue(45)
    assert dialog._flush_save()
    assert read(home)["ai"]["max_tokens"] is None and saved[0][0].ai.max_tokens is None
    dialog.max_tokens_auto.setChecked(False)
    assert dialog.max_tokens.isEnabled()
    dialog.max_tokens.setValue(512)
    assert dialog._flush_save()
    assert read(home)["ai"]["max_tokens"] == 512 and saved[-1][0].ai.max_tokens == 512
    dialog.max_tokens_auto.setChecked(True)
    assert dialog._flush_save()
    assert read(home)["ai"]["max_tokens"] is None and saved[-1][0].ai.max_tokens is None
    # 给不出范围外的数：1 到 63 写进去也会被读配置时改成 64，不如在框里就给不出
    dialog.max_tokens_auto.setChecked(False)
    for typed, shown in ((1, 64), (99999, 8192)):
        dialog.max_tokens.setValue(typed)
        assert dialog.max_tokens.value() == shown
    # 文件里已经填了数的：一打开就是「自动」关着，框里摆的就是那个数
    config = config_from_dict({"ai": {"api_key": KEY, "model": "m0", "max_tokens": 2048}}, env={})
    dialog, _home, _saved = make(config=config, muted=False)
    assert dialog.max_tokens_auto.isChecked() is False and dialog.max_tokens.value() == 2048
    assert dialog.max_tokens.isEnabled()


def test_extra_request_fields_are_written_only_once_edited(make, clean_env):
    """「请求的额外字段」没动过：文件里不写这一项，读的时候按服务商自动带。
    动过了才写，而且整个换掉：框里是什么文件里就是什么。"""
    dialog, home, saved = make(muted=False)
    assert dialog.extra_body.text() == '{"thinking":{"type":"disabled"}}', (
        "摆的就是现在认下来的那份"
    )
    assert dialog.values().ai.extra_body == {"thinking": {"type": "disabled"}}
    dialog.timeout.setValue(45)
    assert dialog._flush_save()
    assert "extra_body" not in read(home)["ai"], "没动过就不写"
    dialog.extra_body.setText('{"thinking": {"type": "enabled"}}')
    dialog.extra_body.editingFinished.emit()
    assert dialog._flush_save()
    assert read(home)["ai"]["extra_body"] == {"thinking": {"type": "enabled"}}
    assert saved[-1][0].ai.extra_body == {"thinking": {"type": "enabled"}}
    dialog.extra_body.setText('{"top_k": 5}')
    dialog.extra_body.editingFinished.emit()
    assert dialog._flush_save()
    assert read(home)["ai"]["extra_body"] == {"top_k": 5}, "整个换掉：旧字段不留在文件里"
    dialog.extra_body.clear()  # 清空就是「什么都不额外带」
    dialog.extra_body.editingFinished.emit()
    assert dialog._flush_save()
    assert read(home)["ai"]["extra_body"] == {} and saved[-1][0].ai.extra_body == {}
    assert config_from_dict(read(home), env={}).ai.extra_body == {}


def test_file_saved_extra_fields_are_shown_and_kept_as_they_are(make, clean_env):
    """文件里自己写过额外字段的：框里摆的就是那一份，没动过就一直留着，换了服务商也照它来。"""
    stored = {"ai": {"api_key": KEY, "model": "m0", "extra_body": {"x": 1}}}
    dialog, home, _saved = make(config=config_from_dict(stored, env={}), muted=False)
    _written_config(home, stored)
    assert dialog.extra_body.text() == '{"x":1}' and dialog.values().ai.extra_body == {"x": 1}
    dialog.provider.setCurrentIndex(dialog.provider.findData("ollama"))
    assert dialog.values().ai.extra_body == {"x": 1}
    dialog.timeout.setValue(45)
    assert dialog._flush_save()
    assert read(home)["ai"]["extra_body"] == {"x": 1}, "没动过，原样留着"
    assert read(home)["ai"]["provider"] == "ollama"

    # 文件里写了空对象（智谱：什么都别额外带）也是「自己写的」，和自动带的那份分得开
    empty = {"ai": {"api_key": KEY, "model": "m0", "extra_body": {}}}
    cleared, _home, _saved = make(config=config_from_dict(empty, env={}), muted=False)
    assert cleared.extra_body.text() == "" and cleared.values().ai.extra_body == {}

    # 没另写过、在窗口里换了服务商：跟着新服务商走，和读文件是同一个规矩
    plain = {"ai": {"api_key": KEY, "model": "m0"}}
    switched, _home, _saved = make(config=config_from_dict(plain, env={}), muted=False)
    assert switched.values().ai.extra_body == {"thinking": {"type": "disabled"}}
    switched.provider.setCurrentIndex(switched.provider.findData("ollama"))
    assert switched.values().ai.extra_body == {}
    # 文件里自己写的那一份：换了服务商，框里摆的还是它
    assert dialog.extra_body.text() == '{"x":1}'


def test_the_extra_fields_box_follows_the_address_until_it_is_edited(make, clean_env):
    """没动过「请求的额外字段」：换了服务商，框里摆的也跟着换成那一家自动带的。
    不然从智谱换到别家，框里还留着智谱那一份，看上去像还在带着，其实早就不带了。
    动过之后就是自己写的，不跟着变。"""
    dialog, home, _saved = make(muted=False)
    assert dialog.extra_body.text() == '{"thinking":{"type":"disabled"}}'
    dialog.provider.setCurrentIndex(dialog.provider.findData("deepseek"))
    assert dialog.extra_body.text() == "", "别家不自动带任何字段，框是空的"
    dialog.provider.setCurrentIndex(dialog.provider.findData("zhipu"))
    assert dialog.extra_body.text() == '{"thinking":{"type":"disabled"}}'
    assert dialog._flush_save() and "extra_body" not in read(home)["ai"], "只是摆出来看看"
    assert dialog._extra_body_edited is False

    # 手改地址、清空地址也算：清空了沿用原来那一家
    dialog.api_base.setText(OLLAMA_URL)
    assert dialog.extra_body.text() == ""
    dialog.api_base.clear()
    assert dialog.extra_body.text() == '{"thinking":{"type":"disabled"}}'

    # 动过了：换服务商也不跟着变
    dialog.extra_body.setText('{"top_k": 5}')
    dialog.extra_body.editingFinished.emit()
    assert dialog._flush_save() and read(home)["ai"]["extra_body"] == {"top_k": 5}
    dialog.provider.setCurrentIndex(dialog.provider.findData("ollama"))
    assert dialog.extra_body.text() == '{"top_k": 5}', "自己敲的那几个字原样留着"
    assert dialog.values().ai.extra_body == {"top_k": 5}


def test_an_extra_field_that_is_not_a_json_object_only_shows_a_red_note(make, clean_env):
    dialog, home, saved = make(muted=False)
    stored = {"ai": {"api_key": KEY, "model": "m0"}}
    _written_config(home, stored)
    assert dialog._extra_body_note.isHidden()
    for bad in ("不是 JSON", "[1, 2]", '"就是一句话"', "3"):
        dialog.extra_body.setText(bad)
        dialog.extra_body.editingFinished.emit()
        assert not dialog._extra_body_note.isHidden(), bad
        assert dialog._extra_body_note.text() == i18n.tr("set_extra_body_bad")
    assert dialog._flush_save() and read(home) == stored, "写坏了不落盘"
    dialog.extra_body.setText('{"good": true}')
    dialog.extra_body.editingFinished.emit()
    assert dialog._extra_body_note.isHidden()
    dialog.extra_body.setText("又坏了")
    dialog.extra_body.editingFinished.emit()
    assert not dialog._extra_body_note.isHidden()
    dialog.timeout.setValue(45)
    assert dialog._flush_save()
    assert read(home)["ai"]["extra_body"] == {"good": True}, "上一次合法的内容留着"
    assert dialog.values().ai.extra_body == {"good": True}


# ---------------------------------------------------------------- 配置带得走：导出
def _save_as(monkeypatch, path):
    """「导出配置」的文件对话框：不弹窗，就说存到 ``path``。返回它被问到的话。"""
    from deskling.ui import settings as settings_module

    asked = []

    def fake(parent, title, start, name_filter, selected_filter="", options=None):
        asked.append((title, Path(start).name, options))
        return str(path), ""

    monkeypatch.setattr(settings_module.QFileDialog, "getSaveFileName", staticmethod(fake))
    return asked


def _open_as(monkeypatch, path):
    """「导入配置」的文件对话框：不弹窗，就说选的是 ``path``。"""
    from deskling.ui import settings as settings_module

    asked = []

    def fake(parent, title, start, name_filter):
        asked.append((title, start))
        return str(path), ""

    monkeypatch.setattr(settings_module.QFileDialog, "getOpenFileName", staticmethod(fake))
    return asked


def test_export_masks_the_key_unless_the_owner_asks_for_plain_text(
    make, monkeypatch, tmp_path, clean_env
):
    """导出的文件里 Key 默认打码：三颗按钮里回车落在「打码」上，Esc 是不导了。"""
    from deskling.ui import settings as settings_module

    _confirm_boxes(monkeypatch)
    target = tmp_path / "exports" / "deskling-config.json"
    dialog, home, _saved = make()
    dialog.model.setText("typed-model")
    dialog.model.editingFinished.emit()  # 还在防抖里没落盘
    asked = _save_as(monkeypatch, target)
    FakeMessageBox.pick = 1  # 三颗按钮：带上明文、打码、取消
    dialog.export_btn.click()
    (box,) = FakeMessageBox.made
    assert box.title == "导出的文件里 Key 怎么写"
    assert [text for text, _role in box.added] == ["带上 Key 明文", "导出，Key 打码", "取消"]
    assert box.default == "导出，Key 打码" and box.escape == "取消"
    text = target.read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["ai"]["api_key"] == "***" and KEY not in text
    assert data["ai"]["model"] == "typed-model", "防抖里还没落盘的先落盘再导出"
    assert read(home)["ai"]["model"] == "typed-model"
    assert asked == [
        (
            "导出配置",
            "deskling-config.json",
            settings_module.QFileDialog.Option.DontConfirmOverwrite,
        )
    ]
    assert dialog._status.text() == "配置导出了：deskling-config.json"

    plain = tmp_path / "exports" / "plain.json"
    _save_as(monkeypatch, plain)
    FakeMessageBox.pick = 0  # 主人自己选了「带上 Key 明文」
    dialog.export_btn.click()
    assert json.loads(plain.read_text(encoding="utf-8"))["ai"]["api_key"] == KEY

    neither = tmp_path / "exports" / "neither.json"
    _save_as(monkeypatch, neither)
    FakeMessageBox.pick = 2
    dialog.export_btn.click()
    assert not neither.exists(), "选了取消就什么都不写"
    assert "neither" not in dialog._status.text()


def test_export_does_not_ask_about_the_key_when_there_is_none(
    make, monkeypatch, tmp_path, clean_env
):
    _confirm_boxes(monkeypatch)
    target = tmp_path / "deskling-config.json"
    dialog, _home, _saved = make(config=config_from_dict({"ai": {"model": "m0"}}, env={}))
    _save_as(monkeypatch, target)
    dialog.export_btn.click()
    assert FakeMessageBox.made == []
    assert json.loads(target.read_text(encoding="utf-8"))["ai"].get("api_key", "") == ""


def test_export_asks_before_covering_an_existing_file(make, monkeypatch, tmp_path, clean_env):
    _confirm_boxes(monkeypatch)
    target = tmp_path / "deskling-config.json"
    target.write_text("旧的内容", encoding="utf-8")
    dialog, _home, _saved = make(config=config_from_dict({}, env={}))  # 没有真 Key：只问盖不盖
    _save_as(monkeypatch, target)
    dialog.export_btn.click()
    (box,) = FakeMessageBox.made
    assert (box.title, box.text) == (
        "已经有这个文件了",
        "「deskling-config.json」已经在了。盖掉它吗？",
    )
    assert [text for text, _role in box.added] == ["取消", "盖掉"]
    assert box.default == "取消" and box.escape == "取消"
    assert target.read_text(encoding="utf-8") == "旧的内容"
    FakeMessageBox.pick = "confirm"
    dialog.export_btn.click()
    assert "旧的内容" not in target.read_text(encoding="utf-8")
    assert json.loads(target.read_text(encoding="utf-8"))["pomodoro"]["work_min"] == 25


def test_export_adds_the_extension_and_says_so_when_it_cannot_write(
    make, monkeypatch, tmp_path, clean_env
):
    from deskling.ui import settings as settings_module

    _confirm_boxes(monkeypatch)
    target = tmp_path / "没有扩展名"
    dialog, _home, _saved = make(config=config_from_dict({}, env={}))
    _save_as(monkeypatch, target)
    dialog.export_btn.click()
    assert target.with_name("没有扩展名.json").is_file()
    assert dialog._status.text() == "配置导出了：没有扩展名.json"

    broken = {"on": True}
    real_write = settings_module.write_export

    def write(path, text):
        if broken["on"]:
            raise OSError("磁盘满了")
        real_write(path, text)

    monkeypatch.setattr(settings_module, "write_export", write)
    elsewhere = tmp_path / "别的盘" / "deskling-config.json"
    _save_as(monkeypatch, elsewhere)
    dialog.export_btn.click()
    assert dialog._status.text() == "配置没能导出：磁盘满了"
    assert not elsewhere.exists(), "写不进去不留下一半的文件"
    broken["on"] = False
    dialog.export_btn.click()
    assert elsewhere.is_file() and dialog._status.text() == "配置导出了：deskling-config.json"


# ---------------------------------------------------------------- 配置带得走：导入
def test_import_overlays_the_config_and_rebuilds_every_page(make, monkeypatch, tmp_path, clean_env):
    """导入是盖上去的：文件里写了的项换成文件里的，没写的、注释都原样留着；
    每一页按新的配置原地重建，还停在原来那一页。"""
    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"
    dialog, home, saved = make(muted=False)
    _written_config(
        home, {"_说明": "留着我", "ai": {"api_key": KEY, "model": "m0"}, "sound": {"volume": 0.9}}
    )
    old_pages = list(dialog._pages)
    dialog._content.setCurrentIndex(RHYTHM)
    _incoming(
        tmp_path,
        {
            "sound": {"volume": 0.2},
            "behavior": {"hourly_line_budget": 6},
            "_备注": "导入文件里的注释不跟过来",
        },
    )
    asked = _open_as(monkeypatch, tmp_path / "incoming.json")
    dialog.import_btn.click()
    (confirm,) = FakeMessageBox.made
    assert (confirm.title, [text for text, _role in confirm.added]) == (
        "导入这份配置？",
        ["取消", "导入"],
    )
    assert confirm.text == "文件里写了的项会换成文件里的，没写的保持现在的样子。"
    assert asked == [("导入配置", str(Path.home()))]
    assert read(home) == {
        "_说明": "留着我",
        "ai": {"api_key": KEY, "model": "m0"},
        "sound": {"volume": 0.2},
        "behavior": {"hourly_line_budget": 6},
    }
    assert (saved[0][0].sound.volume, saved[0][0].behavior.hourly_line_budget) == (0.2, 6)
    assert len(saved) == 1, "应用一次"
    assert dialog.volume.value() == 20
    assert dialog.api_key.text() == KEY, "文件里没写 Key：还是这边的"
    assert dialog._content.currentIndex() == RHYTHM and dialog._content.count() == 10
    assert all(new is not old for new, old in zip(dialog._pages, old_pages))
    for page_no in range(10):
        assert dialog._content.widget(page_no).page is dialog._pages[page_no]
    assert dialog._status.text() == "配置导入了"

    dialog.nap_max.setValue(45)  # 导入之后接着改：导入进来的值不会被冲回去
    assert dialog._flush_save()
    after = read(home)
    assert (
        after["sound"] == {"volume": 0.2, "voice": False}
        and after["behavior"]["hourly_line_budget"] == 6
    )
    assert after["sleep"]["auto_max"] == 45
    assert saved[-1][0].sound.volume == 0.2
    dialog._search.setText("音量")  # 重建过的窗口照样搜
    assert any(unit.isAncestorOf(dialog.volume) for _page, unit, _at in dialog._moved)
    dialog._search.clear()
    assert dialog._moved == []


def test_a_masked_export_travels_to_another_computer_without_the_key(
    make, monkeypatch, tmp_path, qtbot, clean_env
):
    """换电脑：这台导出（Key 打码），那台导入。那台自己的 Key 原样留着，别的设置都跟过去。"""
    _confirm_boxes(monkeypatch)
    here, _home, _saved = make(muted=False)
    here.timeout.setValue(45)
    here.extra_body.setText('{"x": 1}')
    here.extra_body.editingFinished.emit()
    target = tmp_path / "deskling-config.json"
    _save_as(monkeypatch, target)
    FakeMessageBox.pick = 1
    here.export_btn.click()
    assert KEY not in target.read_text(encoding="utf-8")

    other_key = "sk-second-computer-0987654321abcdef"  # 假 Key：扫描放行的是后面这截 abcdef
    other_home = tmp_path / "另一台电脑"
    other_home.mkdir()
    got = []
    there = SettingsDialog(
        config_from_dict({"ai": {"api_key": other_key, "model": "their-model"}}, env={}),
        home=other_home,
        muted=False,
        on_save=lambda cfg, muted: got.append(cfg),
    )
    qtbot.addWidget(there)
    _written_config(other_home, {"ai": {"api_key": other_key, "model": "their-model"}})
    FakeMessageBox.pick = "confirm"
    _open_as(monkeypatch, target)
    there.import_btn.click()
    imported = read(other_home)["ai"]
    assert imported["api_key"] == other_key, "那台自己的 Key 留着"
    assert imported["model"] == "m0" and imported["timeout_sec"] == 45.0
    assert imported["extra_body"] == {"x": 1}
    assert there.api_key.text() == other_key and there.timeout.value() == 45
    assert got[-1].ai.api_key == other_key and got[-1].ai.timeout_sec == 45.0
    box = FakeMessageBox.made[-1]
    assert (box.title, box.text) == (
        "导入了，有几句要说的",
        "文件里的 Key 是打码的或者是空的，你这边的 Key 原样留着。",
    )


@pytest.mark.parametrize(
    "data, words",
    [
        ("", "这个文件是空的"),
        ("   \n", "这个文件是空的"),
        ("这不是 JSON", "不是合法的 JSON"),
        # 报错点在哪一行各版本解析器不一样（3.13 起认得尾逗号、指到逗号那行），
        # 用单行的坏文件：哪一版都报第 1 行
        ('{"ai": {"model": "x",}}', "第 1 行"),
        ("[1, 2, 3]", "最外层"),
    ],
)
def test_a_broken_file_is_refused_in_plain_words(
    make, monkeypatch, tmp_path, clean_env, data, words
):
    """坏文件导入不了，但要说人话：哪一种坏说哪一种，JSON 写坏的报到第几行。
    配置文件一个字不动，窗口照常能用。"""
    _confirm_boxes(monkeypatch)
    dialog, home, saved = make(muted=False)
    before = _written_config(home, {"ai": {"api_key": KEY, "model": "m0"}})
    _open_as(monkeypatch, _incoming(tmp_path, data))
    dialog.import_btn.click()
    (box,) = FakeMessageBox.made
    assert box.title == "这份文件导入不了" and words in box.text
    assert box.icon == QMessageBox.Icon.Warning
    assert [text for text, _role in box.added] == ["知道了"]
    assert box.default == "知道了"
    assert (home / paths.CONFIG_FILE).read_text(encoding="utf-8") == before
    assert saved == []
    dialog.nap_chance.setValue(30)
    assert dialog._flush_save(), "窗口还活着，照常能用"


def test_a_file_that_cannot_be_read_or_is_too_big_is_refused_too(
    make, monkeypatch, tmp_path, clean_env
):
    _confirm_boxes(monkeypatch)
    dialog, _home, _saved = make(muted=False)
    _open_as(monkeypatch, tmp_path)  # 选了个文件夹
    dialog.import_btn.click()
    assert "读不出来" in FakeMessageBox.made[-1].text
    big = tmp_path / "big.json"
    big.write_text(json.dumps({"pad": "x" * IMPORT_MAX_BYTES}), encoding="utf-8")
    _open_as(monkeypatch, big)
    dialog.import_btn.click()
    assert "太大" in FakeMessageBox.made[-1].text
    assert len(FakeMessageBox.made) == 2, "连确认框都没弹：根本到不了那一步"


def test_import_reports_unknown_keys_and_corrected_values(make, monkeypatch, tmp_path, clean_env):
    """不认识的键不导进来，写得不对的值按能用的来，两样都告诉人；程序照常起得来。"""
    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"
    dialog, home, saved = make(muted=False)
    _written_config(home, {"ai": {"api_key": KEY, "model": "m0"}})
    _incoming(
        tmp_path,
        {
            "sound": {"volume": 5},
            "behavior": {"nap_chance": "乱写"},
            "what": {"ever": 1},
            "ai": {"totally_new": True, "model": "from-file"},
        },
    )
    _open_as(monkeypatch, tmp_path / "incoming.json")
    dialog.import_btn.click()
    assert read(home) == {
        "ai": {"api_key": KEY, "model": "from-file"},
        "sound": {"volume": 1.0},
        "behavior": {"nap_chance": 0.2},
    }
    assert (saved[0][0].sound.volume, saved[0][0].behavior.nap_chance) == (1.0, 0.2)
    assert dialog.volume.value() == 100 and dialog.nap_chance.value() == 20
    box = FakeMessageBox.made[-1]
    assert box.title == "导入了，有几句要说的"
    assert box.text.splitlines() == [
        "这些键程序不认识，没有导进来：what, ai.totally_new",
        "这些值超出了范围或者写得不对，按能用的值来了：behavior.nap_chance, sound.volume",
    ]


def test_long_lists_of_keys_only_say_how_many_are_left(make, monkeypatch, tmp_path, clean_env):
    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"
    dialog, _home, _saved = make(muted=False)
    _incoming(tmp_path, {"sound": {"volume": 0.3}, "ai": {f"new_key_{n}": n for n in range(10)}})
    _open_as(monkeypatch, tmp_path / "incoming.json")
    dialog.import_btn.click()
    text = FakeMessageBox.made[-1].text
    assert text.startswith("这些键程序不认识，没有导进来：ai.new_key_0, ai.new_key_1, ")
    assert text.endswith("ai.new_key_7，还有 2 项")
    nine = [f"a.{n}" for n in range(9)]
    assert SettingsDialog._listed(nine).endswith("a.7，还有 1 项")
    assert SettingsDialog._listed(nine[:8]) == ", ".join(nine[:8])


def test_a_file_with_nothing_the_app_knows_changes_nothing(make, monkeypatch, tmp_path, clean_env):
    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"
    dialog, home, saved = make(muted=False)
    old_pages = list(dialog._pages)
    _open_as(monkeypatch, _incoming(tmp_path, "{}"))
    dialog.import_btn.click()
    (box,) = FakeMessageBox.made
    assert (box.title, box.text) == ("没有要改的", "这份文件里没有程序认识的设置，什么都没动。")
    assert not (home / paths.CONFIG_FILE).exists() and saved == []
    assert dialog._pages == old_pages
    _open_as(monkeypatch, _incoming(tmp_path, '{"what": 1}'))
    dialog.import_btn.click()
    assert FakeMessageBox.made[-1].text == "这些键程序不认识，没有导进来：what"


def test_importing_asks_first_and_cancel_leaves_everything_alone(
    make, monkeypatch, tmp_path, clean_env
):
    _confirm_boxes(monkeypatch)
    dialog, home, saved = make(muted=False)
    before = _written_config(home, {"ai": {"api_key": KEY, "model": "m0"}})
    old_pages = list(dialog._pages)
    _open_as(monkeypatch, _incoming(tmp_path, {"sound": {"volume": 0.2}}))
    dialog.import_btn.click()
    (box,) = FakeMessageBox.made
    assert box.default == "取消" and box.escape == "取消"
    assert (home / paths.CONFIG_FILE).read_text(encoding="utf-8") == before
    assert saved == [] and dialog._pages == old_pages and dialog.volume.value() == 100


def test_import_says_so_when_the_config_file_cannot_be_written(
    make, monkeypatch, tmp_path, clean_env
):
    from deskling.ui import settings as settings_module

    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"
    monkeypatch.setattr(settings_module, "apply_import", lambda path, plan: False)
    dialog, home, saved = make(muted=False)
    _open_as(monkeypatch, _incoming(tmp_path, {"sound": {"volume": 0.2}}))
    dialog.import_btn.click()
    box = FakeMessageBox.made[-1]
    assert (box.title, box.text) == (
        "这份文件导入不了",
        "配置文件写不进去。看看主目录是不是只读的。",
    )
    assert box.icon == QMessageBox.Icon.Warning
    assert saved == [] and not (home / paths.CONFIG_FILE).exists()


def test_when_the_app_cannot_apply_an_import_the_window_shows_what_was_imported(
    make, monkeypatch, tmp_path, clean_env
):
    """应用层出错：文件已经导进去了，窗口照导进来的重建，状态条里照实说一句。"""

    def boom(cfg, muted):
        raise RuntimeError("应用层出错了")

    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"
    dialog, home, _saved = make(muted=False, on_save=boom)
    _open_as(monkeypatch, _incoming(tmp_path, {"sound": {"volume": 0.2}}))
    dialog.import_btn.click()
    assert read(home)["sound"] == {"volume": 0.2} and dialog.volume.value() == 20
    assert dialog._status.text() == "设置已经保存，但没能立刻生效。重启之后会按新设置来。"


def test_an_imported_language_is_applied_by_the_app_and_the_window_follows(
    make, monkeypatch, tmp_path, clean_env
):
    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"

    def on_save(cfg, muted):  # 学应用层：保存回调里把全局语言换过去
        i18n.set_language(cfg.ui.language)

    dialog, home, _saved = make(muted=False, on_save=on_save)
    _open_as(monkeypatch, _incoming(tmp_path, {"ui": {"language": "en"}}))
    try:
        dialog.import_btn.click()
        assert [btn.text() for btn in dialog._nav_buttons][0] == "General"
        assert dialog.windowTitle() == "Settings · Deskling"
        assert dialog._search.placeholderText() == "Search settings"
        assert dialog.language.currentData() == "en" and read(home)["ui"] == {"language": "en"}
    finally:
        i18n.set_language("zh")


def test_an_imported_text_size_rebuilds_the_window_at_the_new_size(
    make, monkeypatch, tmp_path, clean_env
):
    monkeypatch.setattr(SettingsDialog, "_screen_cap", lambda self: 704)
    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"

    def on_save(cfg, muted):  # 学应用层
        fonts.set_text_size(cfg.ui.text_size)

    dialog, home, _saved = make(muted=False, on_save=on_save)
    dialog.show()
    _open_as(monkeypatch, _incoming(tmp_path, {"ui": {"text_size": "l"}}))
    dialog.import_btn.click()
    assert dialog.text_size.currentData() == "l"
    assert fonts.text_factor() == fonts.TEXT_SCALES["l"]
    for index in range(10):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        assert dialog.height() <= dialog._screen_cap(), f"第 {index} 页"


def test_a_connection_test_still_in_flight_does_not_write_on_the_rebuilt_page(
    make, qtbot, monkeypatch, tmp_path, clean_env, capsys
):
    """「测试连接」还没回来就导入了一份配置：那一声结果不往重建出来的页面上写
    （它要写的那几行已经不在了），新页面上干干净净。"""
    release, entered, handler = _slow_server()
    opener, _requests = _offline(handler)
    _test_with(monkeypatch, opener)
    _confirm_boxes(monkeypatch)
    FakeMessageBox.pick = "confirm"
    dialog, _home, _saved = make(muted=False)
    dialog.test_btn.click()
    qtbot.waitUntil(entered.is_set, timeout=2000)
    _open_as(monkeypatch, _incoming(tmp_path, {"sound": {"volume": 0.2}}))
    dialog.import_btn.click()
    release.set()
    assert dialog._ping.wait(3000)
    qtbot.wait(200)
    assert dialog.test_btn.isEnabled() and dialog.ping_status.text() == ""
    assert "RuntimeError" not in capsys.readouterr().err


# ---------------------------------------------------------------- 搜索
def _pages_order(dialog):
    """每一页最外层的条目，按先后：控件记它自己，空白和嵌套的布局记 None。搜索完了要一模一样地还回来。"""
    return [
        [page.layout().itemAt(i).widget() for i in range(page.layout().count())]
        for page in dialog._pages
    ]


def _moved_pages(dialog):
    return sorted({dialog._pages.index(page) for page, _unit, _at in dialog._moved})


def _moved_units(dialog):
    return [unit for _page, unit, _at in dialog._moved]


def test_search_collects_matching_rows_from_every_page_and_clearing_puts_them_back(make):
    """打一个词，各页里对得上的行搬到一页里，按原来的页分组；清空，各回各位，次序不变。"""
    from deskling.ui import settings as settings_module

    dialog, _home, _saved, _extras = full_dialog(make)
    before = _pages_order(dialog)
    dialog.show()
    dialog._content.setCurrentIndex(RHYTHM)
    dialog._search.setText("key")
    pages = _moved_pages(dialog)
    assert {AI, HOTKEYS, ADVANCED} <= set(pages), pages
    assert dialog._shell.currentIndex() == 1
    assert dialog._result_head.text() == f"找到 {len(dialog._moved)} 项"
    for page, unit, _at in dialog._moved:
        assert dialog._result_page.isAncestorOf(unit), "搬到结果页里了"
        assert not page.isAncestorOf(unit), "原来的页里不留着"
    assert [head.findChild(QLabel, "sect").text() for head in dialog._result_groups] == [
        i18n.tr(settings_module.NAV_ITEMS[page][0]) for page in pages
    ], "小标题就是这些行原来所在的页，按页的先后排"
    assert len(dialog._result_groups) == len(pages)

    dialog._search.clear()
    assert dialog._shell.currentIndex() == 0 and dialog._moved == [] and dialog._result_groups == []
    assert _pages_order(dialog) == before, "每一页的条目回到原来的位置"
    assert dialog._content.currentIndex() == RHYTHM, "还停在原来那一页"
    assert dialog._result_head.text() == ""


def test_search_understands_both_languages(make):
    """中文界面搜英文词、英文界面搜中文词都找得到：对的是标签和说明的每一种文字。"""
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog._search.setText("volume")
    assert any(unit.isAncestorOf(dialog.volume) for unit in _moved_units(dialog))
    dialog._search.setText("音量")
    assert any(unit.isAncestorOf(dialog.volume) for unit in _moved_units(dialog))
    i18n.set_language("en")
    try:
        dialog._retranslate()  # 打着字在搜的时候换了语言：结果页跟着重来
        assert any(unit.isAncestorOf(dialog.volume) for unit in _moved_units(dialog))
        headers = [
            label.text()
            for head in dialog._result_groups
            for label in head.findChildren(QLabel, "sect")
        ]
        assert headers == ["General"]
    finally:
        i18n.set_language("zh")
    dialog._retranslate()
    assert [
        label.text() for head in dialog._result_groups for label in head.findChildren(QLabel)
    ] == ["常规"]


def test_search_also_looks_at_hints_key_names_and_pack_names(make, tmp_path):
    _with_pack(tmp_path, "cat_fashion", "猫猫换装")
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog._search.setText("timeout_sec")  # 配置里的键名
    assert any(unit.isAncestorOf(dialog.timeout) for unit in _moved_units(dialog))
    dialog._search.setText("猫猫换装")  # 资源包的名字是包里的数据，不走 i18n
    moved = _moved_units(dialog)
    assert len(moved) >= 1 and _moved_pages(dialog) == [PACKS]


def test_every_word_of_the_query_has_to_match(make):
    """几个词用空格隔开是「都要对上」：越搜越少。"""
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog._search.setText("快捷")
    wide = len(dialog._moved)
    dialog._search.setText("快捷 摸一下")
    moved = _moved_units(dialog)
    assert 0 < len(moved) < wide
    assert all(unit.isAncestorOf(dialog._hotkey_edits["pat"]) for unit in moved)


def test_a_search_with_no_match_says_so_and_the_result_page_needs_no_scrolling(make, monkeypatch):
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    monkeypatch.setattr(SettingsDialog, "_screen_cap", lambda self: 768)
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog.show()
    dialog._search.setText("key")
    _settle_layout()
    scroll = dialog._shell.widget(1)
    assert scroll.verticalScrollBar().maximum() == 0, "矮一点的笔记本屏上搜出来的这几行不用滚"
    assert dialog.height() <= 768, "窗口不超出矮一点的笔记本屏"
    dialog._search.setText("zzzz-没有这个词")
    _settle_layout()
    assert dialog._moved == []
    assert dialog._result_head.text() == "没有找到「zzzz-没有这个词」"
    assert scroll.verticalScrollBar().maximum() == 0
    assert dialog._shell.currentIndex() == 1, "结果页留着，那句话才看得见"


def test_what_is_typed_in_the_key_box_is_never_searchable(make):
    """Key 框里的内容不进搜索：搜 Key 的一段，什么都找不到。"""
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog.api_key.setText("sk-original-1234567890-tail")
    dialog._search.setText("original-1234")
    assert dialog._moved == [] and dialog._result_head.text() == "没有找到「original-1234」"
    dialog._search.setText("Key")  # 这一行的标签还是找得到
    assert any(unit.isAncestorOf(dialog.api_key) for unit in _moved_units(dialog))


def test_escape_in_the_search_box_only_clears_the_search(make, qtbot):
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog.show()
    dialog._search.setText("key")
    qtbot.keyClick(dialog._search, Qt.Key.Key_Escape)
    assert dialog._search.text() == "" and dialog._moved == []
    assert dialog.isVisible() and dialog._shell.currentIndex() == 0
    qtbot.keyClick(dialog._search, Qt.Key.Key_Escape)  # 框是空的：Esc 照旧关窗口
    assert not dialog.isVisible()


def test_clicking_a_category_leaves_the_search(make):
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog._search.setText("key")
    assert dialog._moved
    dialog._nav_buttons[RHYTHM].click()
    assert dialog._search.text() == "" and dialog._moved == []
    assert dialog._shell.currentIndex() == 0 and dialog._content.currentIndex() == RHYTHM


def test_a_row_changed_inside_the_results_saves_as_on_its_own_page(make, clean_env):
    """结果页里的行就是各页原来的控件：在结果里改了，照样落盘、照样交给应用层，人还留在结果里。"""
    dialog, home, saved = make(muted=False)
    dialog._search.setText("timeout_sec")
    assert any(unit.isAncestorOf(dialog.timeout) for unit in _moved_units(dialog))
    dialog.timeout.setValue(45)
    assert dialog._flush_save()
    assert read(home)["ai"]["timeout_sec"] == 45.0
    assert saved[-1][0].ai.timeout_sec == 45.0
    assert dialog._shell.currentIndex() == 1, "改完还留在结果页里"
    assert any(unit.isAncestorOf(dialog.timeout) for unit in _moved_units(dialog))


def test_the_find_shortcut_jumps_into_the_search_box(make, qtbot):
    """Ctrl+F / Cmd+F（跟着系统习惯走）：光标直接落进搜索框，打字就能搜。"""
    dialog, _home, _saved, _extras = full_dialog(make)
    dialog.show()
    qtbot.waitActive(dialog)  # 快捷键只认 active 的窗口
    dialog.model.setFocus()
    assert dialog.focusWidget() is dialog.model
    find = QKeySequence(QKeySequence.StandardKey.Find)[0]
    qtbot.keyClick(dialog, Qt.Key(find.key()), Qt.KeyboardModifier(find.keyboardModifiers()))
    qtbot.waitUntil(lambda: dialog.focusWidget() is dialog._search, timeout=2000)
    assert dialog._search.selectedText() == "", "框里本来就没有字，没什么可全选的"
    qtbot.keyClicks(dialog._search, "key")
    assert dialog._moved, "光标进去了，接着敲的就是搜索"

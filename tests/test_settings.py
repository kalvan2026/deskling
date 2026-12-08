"""设置窗口：没有保存按钮，改了什么就立刻落盘并生效，而且绝不碰系统里真的开机自启。"""

import io
import json
import sys
import threading
import time
import urllib.error
from pathlib import Path

import pytest
from conftest import FakeWinreg
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QFrame, QLabel, QMessageBox, QPushButton

from deskling import platform
from deskling.ai import client as ai_client
from deskling.ai import providers
from deskling.core import paths
from deskling.core.config import config_from_dict, read_config_file
from deskling.ui import fonts
from deskling.ui.settings import BAR_DOT, SettingsDialog, _Switch

KEY = "sk-original-1234567890"

# 设置窗口的八个分类：内容区和侧栏用同一个下标，从上到下就是这个顺序
GENERAL, RHYTHM, FOCUS, COMPANY, MEMORY, AI, PACKS, HOTKEYS = range(8)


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
    assert len(dialog._nav_buttons) == 8
    dialog._nav_buttons[PACKS].setChecked(True)
    dialog._content.setCurrentIndex(PACKS)
    page = dialog._content.widget(PACKS)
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


# ---------------------------------------------------------------- 八个分类
def test_sidebar_lists_the_categories_and_each_page_sits_in_its_slot(make):
    """侧栏从上到下八个分类；内容区按同一个下标取页，所以每页得在自己的位置上。"""
    from PySide6.QtWidgets import QToolButton

    dialog, _home, _saved = make(open_privacy=lambda: None)
    navs = [b.text() for b in dialog.findChildren(QToolButton) if b.objectName() == "nav"]
    assert navs == ["常规", "作息", "专注", "陪伴", "记忆", "AI 对话", "资源包", "快捷键"]
    content = dialog._content
    assert content.count() == 8
    general, rhythm, focus, company, memory, ai, _packs, hotkeys = (
        content.widget(i) for i in range(8)
    )
    # 控件都嵌在各自的行里，问「这一页是不是它的祖先」
    assert general.isAncestorOf(dialog.volume) and general.isAncestorOf(dialog.sound)
    assert general.isAncestorOf(dialog.update_btn) and general.isAncestorOf(dialog.privacy_btn)
    assert rhythm.isAncestorOf(dialog.nap_min) and rhythm.isAncestorOf(dialog.bedtime_weekday)
    assert focus.isAncestorOf(dialog.quiet) and focus.isAncestorOf(dialog.focus_mode)
    assert focus.isAncestorOf(dialog.pomodoro_work) and focus.isAncestorOf(dialog.pomodoro_break)
    assert company.isAncestorOf(dialog.hourly_budget) and company.isAncestorOf(dialog.festivals)
    assert memory.isAncestorOf(dialog.memory)
    assert ai.isAncestorOf(dialog.api_key)
    assert hotkeys.isAncestorOf(dialog.hotkeys_on)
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
    assert read(home)["sound"] == {"volume": 0.64}
    (new_config, _muted) = saved[0]
    assert new_config.sound.volume == 0.64
    dialog.volume.setValue(0)
    assert _settled(dialog)
    assert read(home)["sound"] == {"volume": 0.0}  # 拉到头是 0，不是「没存」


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
        data["ai"]["timeout_sec"] = 77  # 假装以后配置里多了这一项、界面还没跟上
        return data

    monkeypatch.setattr(settings_module, "settings_values", with_a_field_the_ui_does_not_show)
    dialog, _home, _saved = make(config=config)
    dialog.idle_sleep.setValue(60)
    assert dialog.values().ai.timeout_sec == 77  # 原样带过去
    assert dialog.values().sleep.idle_sleep_sec == 60  # 界面上改的照改
    assert config.ai.timeout_sec != 77  # 传进来的那份配置没被动过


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
    assert data["sound"] == {"volume": 0.2}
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
    """确认框的替身：记下摆出来的两颗按钮，点哪颗由 ``pick`` 说了算。"""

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
        pass

    def setWindowTitle(self, text):
        self.title = text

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
    assert data["sound"] == {"volume": 0.5} and data["pomodoro"]["work_min"] == 40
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
    """让快捷键三行下面的话都露出来：常占的提醒、认不出来、上次没设上各一句。"""
    dialog._hotkey_edits["come"].setText("Ctrl+Space")
    dialog._hotkey_edits["pat"].setText("乱写")
    dialog.show_hotkey_failures({"chat": "conflict"})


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
    """三档字号下八页都画得出来；新加的控件滚到跟前之后整个都在窗口里，没被裁掉。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    monkeypatch.setitem(settings_module.TAKEN_SHORTCUTS, platform.platform_name(), ("Ctrl+Space",))
    fonts.set_text_size(size)
    dialog, _home, _saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)
    _show_every_hotkey_note(dialog)
    dialog.show()
    for index in range(8):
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
    for index in range(8):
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
    for index in range(8):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        if dialog._content.widget(index).verticalScrollBar().maximum() > 0:
            tall.add(index)
    assert tall and tall != set(range(8)), "大字号下该有放得下的页，也有放不下要滚的页"
    for index in range(8):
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
            if page_no == index:  # 滚到底之后这一页里新加的控件也一个个滚到跟前看
                scroll.ensureWidgetVisible(widget)
                _settle_layout()
                assert _fully_shown(widget), f"第 {index} 页有控件被窗口裁掉"


def test_on_a_laptop_screen_every_page_fits_at_the_default_size(make, monkeypatch):
    """13 寸笔记本那种屏幕（上下留完只剩 704）：默认字号下八页都不用滚，整页一屏看得见。
    大字号下长的页才在页里滚，窗口也不会超出屏幕。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    monkeypatch.setattr(SettingsDialog, "_screen_cap", lambda self: 704)
    monkeypatch.setitem(settings_module.TAKEN_SHORTCUTS, platform.platform_name(), ("Ctrl+Space",))
    dialog, _home, _saved, _extras = full_dialog(make)
    _switch_hotkeys_on(dialog)  # 开关开着、三行下面的话都露出来，是快捷键页最高的时候
    _show_every_hotkey_note(dialog)
    dialog.show()
    for index in range(8):
        dialog._content.setCurrentIndex(index)
        _settle_layout()
        assert dialog._content.widget(index).verticalScrollBar().maximum() == 0, f"第 {index} 页"
    assert dialog.height() < dialog._screen_cap(), "常规页还留着余地，往后加一行两行也不用滚"


def test_the_window_is_never_shorter_than_its_sidebar(make, monkeypatch):
    """窗口高度跟着当前页走，但矮不过侧栏自己（小像 + 八个分类）：矮了，分类行会被压扁。
    默认字号下最矮的几页正好卡在窗口下限上；大字号下侧栏更高，窗口跟着它长。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    for size in ("s", "m", "l"):
        fonts.set_text_size(size)
        dialog, _home, _saved, _extras = full_dialog(make)
        dialog.show()
        side = dialog._side
        for index in range(8):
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
    edit.setText("Ctrl+Alt+Shift+K")
    dialog._on_hotkey_edited()
    assert note.isHidden()
    assert dialog.values().hotkeys.come == "Ctrl+Alt+Shift+K", "常被占着的组合键照样能存"


def test_registration_failures_are_shown_under_their_rows(make, qtbot):
    dialog, _home, _saved, _extras = full_dialog(
        make, hotkey_failures=lambda: {"come": "conflict", "pat": "bogus", "chat": "error"}
    )
    _switch_hotkeys_on(dialog)
    notes = dialog._hotkey_notes
    assert notes["come"].text() == "这个组合键已经被占用了"
    assert notes["pat"].text() == "这个组合键没设上，换一个试试", "不认识的原因码按出错说"
    assert notes["chat"].text() == "这个组合键没设上，换一个试试"
    assert all(not note.isHidden() and "#b4433a" in note.styleSheet() for note in notes.values())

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
        "处久了会慢慢显出一点偏向：以周计，只看你们怎么相处，没有哪边更好。"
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
        "它的脾气会回到刚开始的样子，之后照旧按你们的相处慢慢变。",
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
        ]
        assert [edit.placeholderText() for edit in dialog._hotkey_edits.values()] == ["None"] * 3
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
